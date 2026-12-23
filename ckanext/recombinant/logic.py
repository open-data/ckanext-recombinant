import os
import gettext
from six import string_types
from uuid import UUID, uuid5
from ckan.plugins.toolkit import (
    _,
    chained_action,
    h,
    side_effect_free,
    config,
    get_action
)
from dictdiffer import diff

from typing import Dict, Any, List, Tuple, Union, Optional
from ckan.types import Context, DataDict, Action, ChainedAction
from ckanext.recombinant.types import (
    RecombinantGenoDict,
    RecombinantChromoDict,
    RecombinantDict,
    RecombinantFieldDict
)

from sqlalchemy import and_, text as sa_text
# type_ignore_reason: incomplete typing
from sqlalchemy.exc import NoResultFound, MultipleResultsFound  # type: ignore

from ckanapi import LocalCKAN, NotFound, ValidationError, NotAuthorized
from ckan.logic import get_or_bust
from ckan.model.resource import Resource
from ckan.model.package import Package
from ckan.model.group import Group
from ckan.model import Session
from ckan.common import asbool

from ckanext.datastore.backend import DatastoreBackend
from ckanext.datastore.backend.postgres import (
    DatastorePostgresqlBackend,
    identifier,
    literal_string
)

from ckanext.recombinant.tables import get_geno, get_chromo
from ckanext.recombinant.errors import (
    RecombinantException,
    RecombinantConfigurationError,
    format_trigger_error
)
from ckanext.recombinant.datatypes import datastore_type
from ckanext.recombinant.helpers import _read_choices_file, _get_id_field_dict

RECOMBINANT_UUID_NAMESPACE = UUID('7f3c2a91-8e64-4b5d-a0c7-91e2f6b834ad')


def recombinant_create(context: Context, data_dict: DataDict):
    '''
    Create a dataset with datastore table(s) for an organization and
    recombinant dataset type.

    NOTE: creates deterministic UUIDs for resources and datasets.
          - resources: owner_org + resource_name + "_r"
          - revisions: suffixed with "__revisions"
          - datasets: owner_org + dataset_type + "_d"

    :param dataset_type: recombinant dataset type
    :param owner_org: organization name or id
    '''
    lc, geno, results = _action_find_dataset(context, data_dict)

    if results:
        raise ValidationError(
            {'owner_org': _("dataset type %s already exists for this organization") %
             data_dict['dataset_type']})

    resource_ids = {}
    resources = []
    for chromo in geno['resources']:
        gen_id = str(uuid5(RECOMBINANT_UUID_NAMESPACE,
                           f"{data_dict['owner_org']}_{chromo['resource_name']}_r"))
        resource_ids[chromo['resource_name']] = gen_id
        if chromo['revision_table']:
            tbl = chromo['resource_name'].replace('__revisions', '')
            if tbl not in resource_ids:
                raise ValidationError(
                    {'revision_table': _("Could not find the resource "
                                         "by the name of %s to revise.") % tbl})
            gen_id = resource_ids[tbl] + '__revisions'
            resource_ids[chromo['resource_name']] = gen_id
        # dummy url for old ckan compatibility reasons
        resources.append(dict(_resource_fields(chromo), url='http://', id=gen_id))

    gen_id = str(uuid5(RECOMBINANT_UUID_NAMESPACE,
                       f"{data_dict['owner_org']}_{data_dict['dataset_type']}_d"))

    # check to make sure none of the IDs already exist...
    for rname, rid in resource_ids.items():
        if Resource.get(rid):
            raise ValidationError(
                {'resources': _("Resource already exists for {rname}. Please contact "
                                "<a href='mailto:{support}'>{support}</a> "
                                "for assistance.").format(
                                    rname=rname,
                                    support=h.support_email_address()
                                )})
    if Package.get(gen_id):
        raise ValidationError(
            {'dataset': _("Dataset already exists for {dtype}. Please contact "
                          "<a href='mailto:{support}'>{support}</a> "
                          "for assistance.").format(
                              dtype=data_dict['dataset_type'],
                              support=h.support_email_address()
                          )})

    dataset = lc.action.package_create(
        type=data_dict['dataset_type'],
        owner_org=data_dict['owner_org'],
        resources=resources,
        **_dataset_fields(geno),
        id=gen_id)

    dataset = _update_dataset(lc, geno, dataset)
    return _update_datastore(lc, geno, dataset)


def recombinant_update(context: Context, data_dict: DataDict):
    '''
    Update a dataset's datastore table(s) for an organization and
    recombinant dataset type.

    :param dataset_type: recombinant dataset type
    :param dataset_id: dataset id to update specifically for
    :param owner_org: organization name or id
    :param delete_resources: True to delete extra resources found
    :param force_update: True to force updating of datastore tables
    :param delete_fields: True to delete old fields not in schema,
                          requires force_update=True
    '''
    lc, geno, dataset = _action_get_dataset(context, data_dict)

    dataset = _update_dataset(
        lc, geno, dataset,
        delete_resources=asbool(data_dict.get('delete_resources', False)))
    _update_datastore(
        lc, geno, dataset,
        force_update=asbool(data_dict.get('force_update', False)),
        delete_fields=asbool(data_dict.get('delete_fields', False)))


def recombinant_show(context: Context, data_dict: DataDict) -> RecombinantDict:
    '''
    Return the status of a recombinant dataset including all its tables
    and checking that its metadata is up to date.

    :param dataset_type: recombinant dataset type
    :param owner_org: organization name or id
    '''
    lc, geno, dataset = _action_get_dataset(context, data_dict)

    chromos = dict((chromo['resource_name'], chromo) for chromo in geno['resources'])

    resources = []
    resources_correct = True
    resources_exist = []

    for resource in dataset['resources']:
        resources_exist.append(resource['name'])
        out = {'id': resource['id'],
               'name': resource['name'],
               'description': resource['description']}

        # migration below will update this
        metadata_correct = True
        if (len(chromos) == 1 and len(dataset['resources']) == 1
                and resource['name'] == 'data'):
            resource['name'] = geno['resources'][0]['resource_name']
            metadata_correct = False

        if resource['name'] not in chromos:
            out['error'] = 'unknown resource name'
            resources.append(out)
            continue

        r = chromos[resource['name']]
        metadata_correct = metadata_correct and _resource_match(r, resource)
        resources_correct = resources_correct and metadata_correct
        out['metadata_correct'] = metadata_correct

        out['shortname'] = r.get('shortname', resource['description'])
        out['revision_table'] = r['revision_table']

        try:
            ds = lc.action.datastore_search(
                resource_id=resource['id'],
                limit=0)
            datastore_correct = _datastore_match(r['fields'], ds['fields'])
            out['datastore_correct'] = datastore_correct
            schema_correct = _schema_match(r['fields'], ds['fields'])
            out['schema_correct'] = schema_correct
            resources_correct = resources_correct and datastore_correct
            out['datastore_rows'] = ds.get('total', 0)
            out['datastore_active'] = True
            # compile counts for record states
            if r['stately_records']:
                state_field = h.recombinant_get_field(resource['name'], 'record_state')
                filter_statements = []
                for k in state_field['choices'].keys():
                    filter_statements.append(
                        "COUNT(record_state) FILTER (WHERE "
                        "record_state = {state_lit}) AS {state}".format(
                            state_lit=literal_string(k),
                            state=k))
                # type_ignore_reason: incomplete typing
                backend: DatastorePostgresqlBackend = DatastoreBackend.\
                    get_active_backend()  # type: ignore
                with backend._get_read_engine().begin() as connection:
                    results = connection.execute(sa_text("""
                        SELECT {statements} FROM {res_id};
                    """.format(statements=', '.join(filter_statements),
                               res_id=identifier(resource['id'])))
                               ).mappings().fetchall()
                    out['datastore_record_state_stats'] = results[0]
        except NotFound:
            out['error'] = 'datastore table missing'
            resources_correct = False

        resources.append(out)

    _i = 0
    final_order_index = {}
    for _name, _chromo in chromos.items():
        final_order_index[_name] = _i
        _i += 1
        if _name in resources_exist:
            continue
        resources.append({
            'id': None,
            'name': _name,
            'description': _chromo.get('title', _name),
            'error': 'not found',
        })

    resources = sorted(resources, key=lambda r: final_order_index[r['name']])

    metadata_correct = _dataset_match(geno, dataset)
    return {
        'dataset_type': dataset['type'],
        'owner_org': dataset['organization']['name'],
        'org_title': dataset['organization']['title'],
        'id': dataset['id'],
        'metadata_correct': metadata_correct,
        'all_correct': (metadata_correct and resources_correct
                        and len(dataset['resources']) == len(chromos)),
        'resources': resources,
        'template_updated': geno.get('template_updated'),
        }


def _action_find_dataset(context: Context, data_dict: DataDict) -> Tuple[
        LocalCKAN, RecombinantGenoDict, List[Dict[str, Any]]]:
    '''
    common code for actions that need to check for a dataset based on
    the dataset type and organization name or id
    '''
    dataset_type = get_or_bust(data_dict, 'dataset_type')
    owner_org = Group.get(get_or_bust(data_dict, 'owner_org'))
    dataset_id = data_dict.get('dataset_id', None)

    if not owner_org:
        raise ValidationError(
            {'owner_org': _("Organization not found")})

    if getattr(owner_org, 'state') != 'active':
        raise NotFound(_("Organization not found"))

    try:
        geno = get_geno(dataset_type)
    except RecombinantException:
        raise ValidationError(
            {'dataset_type': _("Recombinant dataset type not found")})

    fresh_context = {}
    if 'ignore_auth' in context:
        fresh_context['ignore_auth'] = context['ignore_auth']

    lc = LocalCKAN(username=context['user'], context=fresh_context)
    result = lc.action.package_search(
        q="type:%s AND organization:%s %s" % (
            dataset_type, owner_org.name,
            'AND id:{0}'.format(dataset_id) if dataset_id else ''),
        include_private=True,
        rows=2,
        extras={'__RECOMBINANT_CONTEXT__': True})
    return lc, geno, result['results']


def _action_get_dataset(context: Context, data_dict: DataDict) -> Tuple[
        LocalCKAN, RecombinantGenoDict, Dict[str, Any]]:
    '''
    common code for actions that need to retrieve a dataset based on
    the dataset type and organization name or id
    '''
    lc, geno, results = _action_find_dataset(context, data_dict)

    if not results:
        raise NotFound()
    if len(results) > 1 and not data_dict.get('ignore_errors'):
        raise ValidationError(
            {'owner_org': _("Multiple datasets exist for type {0} org {1}").format(
                data_dict['dataset_type'], data_dict['owner_org'])})

    return lc, geno, results[0]


def _update_dataset(lc: LocalCKAN,
                    geno: RecombinantGenoDict,
                    dataset: Dict[str, Any],
                    delete_resources: bool = False) -> Dict[str, Any]:
    """
    call lc.action.package_update on dataset if necessary to make its
    metadata match the dataset definition geno
    """
    package_update_required = False
    if not _dataset_match(geno, dataset):
        dataset.update(_dataset_fields(geno))
        package_update_required = True

    chromos = dict((chromo['resource_name'], chromo) for chromo in geno['resources'])

    # migrate recombinant1 datasets which had no resource
    # name to identify resource
    if (len(chromos) == 1 and len(dataset['resources']) == 1
            and dataset['resources'][0]['name'] == 'data'):
        dataset['resources'][0]['name'] = geno['resources'][0]['resource_name']
        package_update_required = True

    # collect updated resources
    out_resources = []
    for resource in dataset['resources']:
        if resource['name'] not in chromos:
            if not delete_resources:
                out_resources.append(resource)
            continue

        r = chromos.pop(resource['name'])

        if not _resource_match(r, resource):
            resource.update(_resource_fields(r))
            package_update_required = True

        out_resources.append(resource)

    # missing resources
    if chromos:
        out_resources.extend(
            # dummy url for old ckan compatibility reasons
            dict(_resource_fields(chromo), url='http://')
            for chromo in chromos.values())
        package_update_required = True

    if (package_update_required or
            len(out_resources) != len(dataset['resources'])):
        dataset['resources'] = out_resources
        dataset = lc.call_action('package_update', dataset)

    return dataset


def _update_datastore(lc: LocalCKAN,
                      geno: RecombinantGenoDict,
                      dataset: Dict[str, Any],
                      force_update: bool = False,
                      delete_fields: bool = False):
    """
    call lc.action.datastore_create to create tables or add
    columns to existing datastore tables based on dataset definition
    geno for existing dataset.
    """
    resource_ids = dict((r['name'], r['id']) for r in dataset['resources'])
    datastore_text_types = geno.get('datastore_text_types', [])

    for chromo in geno['resources']:
        assert chromo['resource_name'] in resource_ids, (
            "dataset missing resource for resource name",
            chromo['resource_name'], dataset['id'])
        resource_id = resource_ids[chromo['resource_name']]
        fields = datastore_fields(chromo['fields'], datastore_text_types)
        do_delete_fields = False
        try:
            ds = lc.action.datastore_search(resource_id=resource_id, limit=0)
        except NotFound:
            pass
        else:
            if not force_update and _datastore_match(chromo['fields'], ds['fields']):
                continue
            # extra work here to maintain existing fields+ordering
            # datastore_create rejects our list otherwise
            fields = ds['fields'][1:]  # trim _id field
            seen = set(f['id'] for f in fields)
            for f in datastore_fields(chromo['fields'], datastore_text_types):
                if f['id'] not in seen:
                    fields.append(f)
            if delete_fields:
                # remove any fields from DS not in Schema
                new_fields = []
                schema_field_ids = set(
                    f['id'] for f in datastore_fields(chromo['fields'],
                                                      datastore_text_types))
                for f in fields:
                    if f['id'] not in schema_field_ids:
                        do_delete_fields = True
                        continue
                    new_fields.append(f)
                fields = new_fields

        trigger_names = _update_triggers(lc, chromo, geno)

        chromo_foreign_keys = chromo.get('datastore_foreign_keys', None)
        foreign_keys = {}
        if chromo_foreign_keys:
            for f_table, field_map in chromo_foreign_keys.items():
                for _chromo in geno['resources']:
                    # try to get the resource id from chromo name
                    if f_table == _chromo['resource_name']:
                        foreign_keys[resource_ids[_chromo['resource_name']]] = \
                            field_map
                        break
                else:
                    foreign_keys[f_table] = field_map

        indices = chromo.get('datastore_indexes', [])
        if isinstance(indices, str):
            if not indices:
                indices = []
            else:
                indices = [indices]
        if chromo['stately_records']:
            indices.append('record_state')
        lc.action.datastore_create(
            resource_id=resource_id,
            fields=fields,
            delete_fields=do_delete_fields,
            primary_key=chromo.get('datastore_primary_key', []),
            foreign_keys=foreign_keys,
            indexes=indices,
            triggers=[{'function': str(f)} for f
                      in trigger_names['BEFORE INSERT OR UPDATE']],
            delete_triggers=[{'function': str(f)} for f
                             in trigger_names['BEFORE DELETE']],
            force=True)
        if chromo.get('custom_psql'):
            custom_psql = chromo['custom_psql'].format(
                index_name=resource_id.replace('-', '_'),
                table_name=identifier(resource_id))
            # type_ignore_reason: incomplete typing
            backend: DatastorePostgresqlBackend = DatastoreBackend.\
                get_active_backend()  # type: ignore
            with backend._get_write_engine().begin() as connection:
                connection.execute(sa_text(custom_psql))


def _update_triggers(lc: LocalCKAN, chromo: RecombinantChromoDict,
                     geno: RecombinantGenoDict) -> Dict[str, List[str]]:
    definitions: Dict[str, Any] = dict(chromo.get('trigger_strings', {}))
    trigger_names = {
        'BEFORE INSERT OR UPDATE': [],
        'BEFORE DELETE': [],
    }

    definitions['sequence_name'] = None
    definitions['sequence_modulo_offset'] = None
    if chromo.get('use_sequence') and geno.get('datastore_create_sequences'):
        definitions['sequence_name'] = chromo['use_sequence']
        definitions['sequence_modulo_offset'] = geno[
            'datastore_create_sequences'][chromo['use_sequence']]

    for f in chromo['fields']:
        if 'choices' in f:
            if f['datastore_id'] in definitions:
                raise RecombinantConfigurationError(
                    "trigger_string {name} can't be used because that "
                    "name is required for the {name} field choices".format(
                        name=f['datastore_id']))
            definitions[f['datastore_id']] = sorted(f['choices'])
        elif 'choices_file' in f and '_path' in chromo:
            if f['datastore_id'] in definitions:
                raise RecombinantConfigurationError(
                    "trigger_string {name} can't be used because that "
                    "name is required for the {name} field choices".format(
                        name=f['datastore_id']))
            definitions[f['datastore_id']] = sorted(_read_choices_file(chromo, f))

    def _maybe_create_psql_func(trigger_definition: Union[Dict[str, str], str],
                                trigger_type: str):
        if isinstance(trigger_definition, dict):
            if len(trigger_definition) != 1:
                raise RecombinantConfigurationError(
                    "inline trigger may have only one key: " + repr(
                        trigger_definition.keys()))
            ((trname, trcode),) = trigger_definition.items()
            trigger_names[trigger_type].append(trname)
            try:
                lc.action.datastore_function_create(
                    name=str(trname),
                    or_replace=True,
                    rettype='trigger',
                    definition=str(trcode).format(**dict(
                        (dkey, _pg_value(dvalue))
                        for dkey, dvalue in definitions.items())))
            except NotAuthorized:
                pass  # normal users won't be able to reset triggers
        else:
            trigger_names[trigger_type].append(trigger_definition)

    for tr in chromo.get('triggers', []):
        _maybe_create_psql_func(tr, 'BEFORE INSERT OR UPDATE')

    for tr in chromo.get('delete_triggers', []):
        _maybe_create_psql_func(tr, 'BEFORE DELETE')

    return trigger_names


def _pg_value(value: Any) -> str:
    if value is None:
        return 'NULL'
    if isinstance(value, string_types):
        return literal_string(str(value))
    if isinstance(value, int):
        return str(value)
    return 'ARRAY[' + ','.join(literal_string(str(c)) for c in value) + ']'


def _dataset_fields(geno: RecombinantGenoDict) -> Dict[str, Any]:
    """
    return the dataset metadata fields created for dataset definition geno
    """
    return {'title': geno['title'], 'notes': geno.get('notes', '')}


def _dataset_match(geno: RecombinantGenoDict, dataset: Dict[str, Any]) -> bool:
    """
    return True if dataset metadata matches expected fields for dataset type dt
    """
    return all(dataset[k] == v for (k, v) in _dataset_fields(geno).items())


def _resource_fields(chromo: RecombinantChromoDict) -> Dict[str, Any]:
    """
    return the resource metadata fields created for resource definition chromo
    """
    return {'name': chromo['resource_name'],
            'description': chromo['title'],
            'url_type': 'datastore'}


def _resource_match(chromo: RecombinantChromoDict, resource: Dict[str, Any]) -> bool:
    """
    return True if resource metadatas matches expected fields for sheet r
    """
    return all(resource[k] == v for (k, v) in _resource_fields(chromo).items())


def datastore_column_type(t: str, text_types: List[str]) -> str:
    """
    return postgres column type for field type t
    if text_types is true return simple types (almost all text)
    for backwards compatibility
    """
    if text_types:
        return 'bigint' if datastore_type[t].whole_number else 'text'
    if t == 'money':
        return 'numeric'
    return 'int' if t in ('year', 'month') else t


def datastore_fields(fs: List[RecombinantFieldDict], text_types: List[str]) -> List[
        Dict[str, Any]]:
    """
    return the datastore field definitions for fields fs
    """
    return [{'id': f['datastore_id'],
             'type': datastore_column_type(
                 f['datastore_type'], text_types)}
            for f in fs
            if not f.get('published_resource_computed_field', False)]


def _datastore_match(fs: List[RecombinantFieldDict],
                     ds_fields: List[Dict[str, Any]]) -> bool:
    """
    return True if existing datastore column fields include fields
    defined in fs.
    """
    # XXX: does not check types or extra columns at this time
    existing = set(c['id'] for c in ds_fields)
    return all(f['datastore_id'] in existing for f in fs
               if not f.get('published_resource_computed_field', False))


def _schema_match(fs: List[RecombinantFieldDict],
                  ds_fields: List[Dict[str, Any]]) -> bool:
    """
    return True if datastore column fields are all fields defined in fs.
    """
    # XXX: does not check types or extra columns at this time
    existing = set(f['datastore_id'] for f in fs
                   if not f.get('published_resource_computed_field', False))
    return all(c['id'] in existing for c in ds_fields
               if c['id'] != '_id')


@chained_action
@side_effect_free
def recombinant_datastore_info(up_func: Action,
                               context: Context,
                               data_dict: DataDict) -> ChainedAction:
    """
    Wraps datastore_info action to add Recombinant schema info
    to Recombinant resources and Published resources.

    Alias for datastore_info
    """
    resource_id = data_dict.get('resource_id', data_dict.get('id'))

    # alias datastore_info so datastore_info?id=ati works
    chromo = None
    try:
        UUID(resource_id)  # is a normal resource id
    except ValueError:
        pass
    try:
        chromo = get_chromo(resource_id)
    except RecombinantException:
        pass
    if chromo and chromo.get('published_resource_id'):
        resource_id = chromo['published_resource_id']

    info = up_func(context, dict(data_dict, id=resource_id))
    chromo = h.get_recombinant_chromo_by_resource_id(resource_id)
    package_type = ''
    recombinant_resource_name = ''
    if not chromo:
        model = context['model']
        result = model.Session.query(model.Package.type, model.Resource.name).join(
            model.Resource,
            and_(model.Resource.package_id == model.Package.id,
                 model.Resource.id == resource_id)).all()

        if result:
            package_type = result[0][0]
            recombinant_resource_name = result[0][1]

        if package_type not in h.recombinant_get_types():
            return info

        chromo = get_chromo(recombinant_resource_name)

    keyed_chromo = {}
    for field in chromo['fields']:
        keyed_chromo[field['datastore_id']] = field

    if chromo['edit_using__id']:
        _id_field = _get_id_field_dict()
        i18n_dir = os.path.join(
            os.path.dirname(__file__),
            'i18n'
        )
        fr = gettext.translation(
            'ckanext-recombinant',
            localedir=i18n_dir,
            languages=['fr'],
            fallback=True
        )
        info['fields'] = [{
            'id': '_id',
            'type': 'int',
            'info': {
                'label_en': _id_field['label'],
                # type_ignore_reason: _get_id_field_dict does not return dicts
                'label_fr': fr.gettext(_id_field['label']),  # type: ignore
                'notes_en': _id_field['description'],
                # type_ignore_reason: _get_id_field_dict does not return dicts
                'notes_fr': fr.gettext(_id_field['description']),  # type: ignore
                'type_override': 'int',
                'datastore_type': 'serial primary key',
            },
            'schema': {
                'native_type': 'int',
                'notnull': True,
                'index_name': None,
                'is_index': False,
                'uniquekey': True,
                'foreignkeys': False,
            },
        }] + info['fields']

    datastore_text_types = []
    geno = get_geno(chromo['dataset_type'])
    if geno:
        datastore_text_types = geno.get('datastore_text_types', [])
    for field in info.get('fields', []):
        if field['id'] == '_id':
            continue
        if field['id'] in keyed_chromo:
            field['type'] = keyed_chromo[field['id']].get('datastore_type')
            # NOTE: important, XLoader expects type_override for sustaining
            #       same data types when loading to the DataStore.
            type_override = field.get('info', {}).get('type_override', '')
            if not type_override:
                type_override = field['type']
            type_override = datastore_column_type(
                type_override, datastore_text_types)
            field['info'] = {
                'label_en': h.recombinant_language_text(
                    keyed_chromo[field['id']].get('label'), 'en'),
                'label_fr': h.recombinant_language_text(
                    keyed_chromo[field['id']].get('label'), 'fr'),
                'notes_en': h.recombinant_language_text(
                    keyed_chromo[field['id']].get('description'), 'en'),
                'notes_fr': h.recombinant_language_text(
                    keyed_chromo[field['id']].get('description'), 'fr'),
                'type_override': type_override,
                'datastore_type': type_override
            }

    return info


def _org_id_from_res_id(resource_id: Optional[str] = None) -> Optional[str]:
    """
    Get a Resource's Organization name/abbreviation from the database.
    """
    if not resource_id:
        return
    try:
        return Session.query(Group.id).join(
            Package,
            Group.id == Package.owner_org).join(
                Resource,
                Resource.package_id == Package.id).filter(
                and_(
                    Resource.id == resource_id,
                    Resource.state == "active",
                    Package.state == "active")).one()[0]
    except (NoResultFound, MultipleResultsFound):
        return


@chained_action
def recombinant_datastore_upsert(up_func: Action,
                                 context: Context,
                                 data_dict: DataDict) -> ChainedAction:
    """
    Wraps datastore_upsert action to split Validation Errors with format_trigger_error.
    """
    resid = data_dict.get('resource_id', data_dict.get('id'))
    if resid and resid.endswith('__revisions'):
        orgid = _org_id_from_res_id(resid)
        if orgid and not h.check_access('organization_update', {'id': orgid}):
            raise NotAuthorized(_('Cannot modify revisions'))
    try:
        return up_func(context, data_dict)
    except ValidationError as e:
        _error_dict = dict(e.error_dict)
        if 'records' not in _error_dict:
            raise
        # type_ignore_reason: incomplete typing
        _error_dict['records'] = list(_error_dict['records'])  # type: ignore
        for record_errs in _error_dict['records']:
            if not isinstance(record_errs, dict):
                continue
            for field, field_errs in record_errs.items():
                record_errs[field] = list(format_trigger_error(field_errs))
        raise ValidationError(_error_dict)


@chained_action
@side_effect_free
def recombinant_datastore_search(up_func: Action,
                                 context: Context,
                                 data_dict: DataDict) -> ChainedAction:
    """
    Alias for datastore_search
    """
    resource_id = data_dict.get('resource_id', data_dict.get('id'))
    chromo = None
    try:
        UUID(resource_id)  # is a normal resource id
        chromo = h.get_recombinant_chromo_by_resource_id(resource_id)
        if not chromo:
            return up_func(context, data_dict)
        # use recombinant datastore_info
        result = up_func(context, data_dict)
        ds_info = get_action('datastore_info')({'ignore_auth': True},
                                               {'resource_id': resource_id})
        result['fields'] = ds_info['fields']
        return result
    except ValueError:
        pass
    try:
        chromo = get_chromo(resource_id)
    except RecombinantException:
        pass
    if not chromo or not chromo.get('published_resource_id'):
        return up_func(context, data_dict)  # no recombinant with that resource name
    result = up_func(context, dict(data_dict,
                                   resource_id=chromo['published_resource_id']))
    # use recombinant datastore_info
    ds_info = get_action('datastore_info')(
        {'ignore_auth': True}, {'resource_id': chromo['published_resource_id']})
    result['fields'] = ds_info['fields']
    return result


@chained_action
@side_effect_free
def recombinant_resource_show(up_func: Action,
                              context: Context,
                              data_dict: DataDict) -> ChainedAction:
    """
    Alias for resource_show
    """
    id = get_or_bust(data_dict, 'id')
    chromo = None
    try:
        UUID(id)  # is a normal resource id
        return up_func(context, data_dict)
    except ValueError:
        pass
    try:
        chromo = get_chromo(id)
    except RecombinantException:
        pass
    if not chromo or not chromo.get('published_resource_id'):
        return up_func(context, data_dict)  # no recombinant with that resource name
    return up_func(context, dict(data_dict, id=chromo['published_resource_id']))


@chained_action
@side_effect_free
def recombinant_package_show(up_func: Action,
                             context: Context,
                             data_dict: DataDict) -> ChainedAction:
    """
    Alias for package_show
    """
    id = get_or_bust(data_dict, 'id')
    geno = None
    try:
        UUID(id)  # is a normal package id
        return up_func(context, data_dict)
    except ValueError:
        pass
    if id not in h.recombinant_get_types():
        return up_func(context, data_dict)
    try:
        geno = get_geno(id)
    except RecombinantException:
        pass
    if not geno or not geno.get('resources'):
        return up_func(context, data_dict)  # no recombinant with that package type
    res_id = None
    for r in geno['resources']:
        res_id = r.get('published_resource_id', res_id)
    if not res_id:
        return up_func(context, data_dict)  # no published resource for package type
    resource = Resource.get(res_id)
    if not resource or not resource.package_id:
        raise NotFound
    return up_func(context, dict(data_dict, id=resource.package_id))


@side_effect_free
def recombinant_record_history(context: Context,
                               data_dict: DataDict) -> List[Dict[str, Any]]:
    """
    Show the full, extensive history of record changes via the
    special __revisions table for a Recombinant resource.

    Requires the resource_id and the _id of the record.
    """
    _id_label = config['ckanext.recombinant._id.label']
    record_id = data_dict.get(_id_label, data_dict.get('_id'))
    res_id = data_dict.get('resource_id', data_dict.get('id'))
    if not res_id:
        raise ValidationError(_('resource_id or id parameter required'))
    if not record_id:
        raise ValidationError(_('%s or _id parameter required') % _id_label)

    filters = {'_id': record_id}
    rev_filters = {f'original_{_id_label}': record_id}
    result = get_action('datastore_search')(context, {
        'resource_id': res_id,
        'filters': filters,
        'limit': 1,
    })

    record = {}
    if len(result['records']) > 0:
        record = result['records'][0]
        record.pop('_id', None)
        record['deleted'] = False
    else:
        # deleted records can still have revision history
        for f in result['fields']:
            if f['id'] == '_id':
                continue
            record[f['id']] = None
        record['deleted'] = True
    record['revision_number'] = 'current'
    record['original_record_created'] = record.get('record_created')
    record['original_record_modified'] = record.get('record_modified')
    record['original_user_modified'] = record.get('user_modified')

    revisions = []
    limit = 500
    offset = 0
    try:
        while True:
            result = get_action('datastore_search')(context, {
                'resource_id': f'{res_id}__revisions',
                'filters': rev_filters,
                'limit': limit,
                'offset': offset,
                'sort': 'revision_number asc',
                'fields': list(record.keys())
            })
            records = result['records']
            revisions.extend(records)
            if len(records) < limit:
                break
            offset += limit
    except (ValidationError, NotFound):
        raise NotFound(_('Revisions table not found for "%s"') % res_id)

    excluded_fields = {
        '_id',
        f'original_{_id_label}',
        'revision_number',
    }
    key_mapping = {
        f'original_{_id_label}': _id_label,
        'original_record_created': 'record_created',
        'original_record_modified': 'record_modified',
        'original_user_modified': 'user_modified',
    }

    def record_snapshot(record: Dict[str, Any]) -> Dict[str, Any]:
        return {
            key_mapping.get(key, key): value
            for key, value in record.items()
            if key not in excluded_fields
        }

    snapshots = []
    if not record['deleted']:
        snapshots = revisions + [record]
    else:
        dupe_rev = dict(revisions[-1])
        dupe_rev['deleted'] = False
        snapshots = revisions[:-1] + [dupe_rev] + [revisions[-1]]
    snapshots = [
        {
            'revision_number': s['revision_number'],
            'modified': s.get('original_record_modified'),
            'record': record_snapshot(s),
        }
        for s in snapshots
    ]
    history = []
    for i, snapshot in enumerate(snapshots):
        changes = []
        if i > 0:
            previous = snapshots[i - 1]['record']
            current = snapshot['record']
            changes = list(diff(previous, current))
        history.append({
            'revision_number': snapshot['revision_number'],
            'modified': snapshot['modified'],
            'record': snapshot['record'],
            'changes': changes,
        })

    return history
