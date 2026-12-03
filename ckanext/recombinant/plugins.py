import importlib
import os
import uuid
from urllib.request import urlopen
from urllib.error import URLError
from logging import getLogger

from typing import Optional, Union, Any, Dict, List, Tuple
from ckan.types import (
    FlattenDataDict,
    FlattenErrorDict,
    FlattenKey,
    Context,
    Callable,
    Action,
    ChainedAction,
    AuthFunction,
    ChainedAuthFunction,
    Schema,
    Validator
)
from ckan.common import CKANConfig

from flask import Blueprint
from click import Command

from ckan.plugins.toolkit import get_validator
import ckan.plugins as p
from ckan.lib.plugins import DefaultDatasetForm, DefaultTranslation

from ckanext.recombinant import (
    logic,
    tables,
    helpers,
    load,
    views,
    views_legacy,
    auth,
    cli,
    validators
)
from ckanext.recombinant.errors import RecombinantException

from ckanext.datastore.interfaces import IDataDictionaryForm

log = getLogger(__name__)


@p.toolkit.blanket.config_declarations
class RecombinantPlugin(p.SingletonPlugin, DefaultDatasetForm, DefaultTranslation):
    p.implements(tables.IRecombinant)
    p.implements(p.IConfigurer)
    p.implements(p.IDatasetForm, inherit=True)
    p.implements(p.IBlueprint)
    p.implements(p.ITemplateHelpers, inherit=True)
    p.implements(p.IActions)
    p.implements(p.ITranslation)
    p.implements(p.IAuthFunctions)
    p.implements(p.IClick)
    p.implements(p.IValidators)
    p.implements(IDataDictionaryForm, inherit=True)

    def update_config(self, config: 'CKANConfig'):
        # add our templates
        p.toolkit.add_template_directory(config, 'templates')
        p.toolkit.add_resource('assets', 'recombinant')

        # read our configuration early
        self._tables_urls = config.get('recombinant.definitions', "").split()
        if not self._tables_urls:
            raise RecombinantException("Missing configuration option "
                                       "recombinant.definitions")
        self._chromos, self._genos = (
            _load_table_definitions(self._tables_urls))
        self._published_resource_ids = {}
        for chname, ch in self._chromos.items():
            pubid = ch.get('published_resource_id')
            if pubid:
                self._published_resource_ids[pubid] = chname

    def package_types(self) -> List[str]:
        return tables.get_dataset_types()

    def create_package_schema(self) -> Schema:
        schema = super(RecombinantPlugin, self).create_package_schema()
        schema['id'] = [generate_uuid]
        schema['name'] = [value_from_id]
        schema['resources']['url'] = [p.toolkit.get_validator('ignore_missing')]

        return schema

    def get_blueprint(self) -> List[Blueprint]:
        return [views_legacy.recombinant_legacy, views.recombinant]

    def prepare_dataset_blueprint(self, package_type: str, bp: Blueprint):
        bp.add_url_rule('/<id>',
                        'dataset_redirect',
                        views.dataset_redirect)
        bp.add_url_rule('/edit/<id>',
                        'dataset_edit_redirect',
                        views.dataset_redirect)
        bp.add_url_rule('/<id>/dictionary/<resource_id>',
                        'resource_data_dict_redirect',
                        views.resource_redirect)
        return bp

    def prepare_resource_blueprint(self, package_type: str, bp: Blueprint):
        bp.add_url_rule('/<resource_id>/edit',
                        'resource_edit_redirect',
                        views.resource_redirect)
        bp.add_url_rule('/<resource_id>',
                        'resource_view_redirect',
                        views.resource_redirect)
        return bp

    def get_helpers(self) -> Dict[str, Callable[..., Any]]:
        return {
            'recombinant_language_text': helpers.recombinant_language_text,
            'recombinant_get_chromo': helpers.recombinant_get_chromo,
            'recombinant_get_geno': helpers.recombinant_get_geno,
            'recombinant_get_types': helpers.recombinant_get_types,
            'recombinant_example': helpers.recombinant_example,
            'recombinant_choice_fields': helpers.recombinant_choice_fields,
            'recombinant_show_package': helpers.recombinant_show_package,
            'recombinant_get_field': helpers.recombinant_get_field,
            'recombinant_published_resource_chromo':
                helpers.recombinant_published_resource_chromo,
            'support_email_address':
                helpers.support_email_address,
            'enable_datatable_editor':
                helpers.enable_datatable_editor,
            }

    def get_actions(self) -> Dict[str, Union[Action, ChainedAction]]:
        return {
            'recombinant_create': logic.recombinant_create,
            'recombinant_update': logic.recombinant_update,
            'recombinant_show': logic.recombinant_show,
            'datastore_info': logic.recombinant_datastore_info,
            'datastore_upsert': logic.recombinant_datastore_upsert,
            'datastore_search': logic.recombinant_datastore_search,
            'resource_show': logic.recombinant_resource_show,
            'package_show': logic.recombinant_package_show,
        }

    # IAuthFunctions
    def get_auth_functions(self) -> Dict[str, Union[AuthFunction,
                                                    ChainedAuthFunction]]:
        return {
            'package_update': auth.package_update,
            'package_create': auth.package_create,
            'datastore_delete': auth.datastore_delete,
        }

    # IClick
    def get_commands(self) -> List[Command]:
        return [cli.get_commands()]

    # IValidators
    def get_validators(self) -> Dict[str, Validator]:
        return {
            'recombinant_foreign_keys': validators.recombinant_foreign_keys,
        }

    # IDataDictionaryForm
    def update_datastore_create_schema(self, schema: Schema) -> Schema:
        recombinant_foreign_keys_validator = get_validator('recombinant_foreign_keys')
        if 'foreign_keys' not in schema:
            schema['foreign_keys'] = []
        # type_ignore_reason: incomplete typing
        schema['foreign_keys'].append(  # type: ignore
            recombinant_foreign_keys_validator)
        return schema


def generate_uuid(value: Any) -> str:
    """
    Create an id for this dataset earlier than normal.
    """
    return str(uuid.uuid4())


def value_from_id(key: FlattenKey,
                  converted_data: FlattenDataDict,
                  errors: FlattenErrorDict,
                  context: Context):
    """
    Copy the 'id' value from converted_data
    """
    converted_data[key] = converted_data[('id',)]


def _load_table_definitions(urls: List[str]) -> Tuple[
        Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    chromos = {}
    genos = {}
    dataset_definitions = {}
    resource_definitions = {}
    published_resource_definitions = {}
    trigger_definitions = {}
    sequence_name_definitions = {}
    sequence_modulo_offset_definitions = {}
    for url in urls:
        is_url = False
        t, p = _load_tables_module_path(url)
        if not t:
            t = _load_tables_url(url)
            is_url = True

        if not t or not p:
            continue

        if t['dataset_type'] in dataset_definitions:
            raise RecombinantException(
                'Recombinant dataset_type "%s" is already '
                'defined in %s. Cannot be redefined in %s.' %
                (t['dataset_type'],
                 dataset_definitions[t['dataset_type']],
                 url))
        genos[t['dataset_type']] = t
        dataset_definitions[t['dataset_type']] = url

        for chromo in t['resources']:
            if chromo['resource_name'] in resource_definitions:
                raise RecombinantException(
                    'Recombinant resource_name "%s" is already '
                    'defined in %s. Cannot be redefined in %s.' %
                    (chromo['resource_name'],
                     resource_definitions[chromo['resource_name']],
                     url))
            if 'datastore_create_sequence' in chromo:
                if chromo['datastore_create_sequence'] in sequence_name_definitions:
                    raise RecombinantException(
                        'Recombinant datastore_create_sequence "%s" is already '
                        'defined in %s. Cannot be redefined in %s.' %
                        (chromo['datastore_create_sequence'],
                         resource_definitions[sequence_name_definitions[
                            chromo['datastore_create_sequence']]],
                         url))
                sequence_name_definitions[
                    chromo['datastore_create_sequence']] = chromo['resource_name']
            if 'sequence_modulo_offset' in chromo:
                if chromo['sequence_modulo_offset'] in sequence_modulo_offset_definitions:
                    raise RecombinantException(
                        'Recombinant sequence_modulo_offset "%s" is already '
                        'defined in %s. Cannot be redefined in %s.' %
                        (t['sequence_modulo_offset'],
                         resource_definitions[sequence_modulo_offset_definitions[
                            chromo['sequence_modulo_offset']]],
                         url))
                sequence_modulo_offset_definitions[
                    chromo['sequence_modulo_offset']] = chromo['resource_name']
            elif 'datastore_create_sequence' in chromo:
                log.warning(
                    'Recombinant resource "%s" has defined datastore_create_sequence '
                    '"%s", but has not defined a sequence_modulo_offset. It is '
                    'recommended to define a unqiue sequence_modulo_offset.' %
                    (chromo['resource_name'], chromo['datastore_create_sequence']))
            if (
              'published_resource_id' in chromo and
              chromo['published_resource_id'] in published_resource_definitions):
                raise RecombinantException(
                    'Published Resource ID "%s" is already '
                    'defined for "%s" in %s. Cannot be redefined in %s.' %
                    (chromo['published_resource_id'],
                     published_resource_definitions[
                         chromo['published_resource_id']]['resource_name'],
                     published_resource_definitions[
                         chromo['published_resource_id']]['url'], url))
            chromo['dataset_type'] = t['dataset_type']
            if 'target_dataset' in t:
                chromo['target_dataset'] = t['target_dataset']
            if 'sequence_modulo_offset' in t:
                chromo['sequence_modulo_offset'] = t['sequence_modulo_offset']
            if is_url:
                chromo['_url_path'] = url.rsplit('/', 1)[0]
            else:  # used for choices_file paths
                chromo['_path'] = os.path.split(p)[0]
            if isinstance(chromo['datastore_primary_key'], str):
                chromo['datastore_primary_key'] = [chromo['datastore_primary_key']]
            chromo['revision_table'] = chromo.get('revision_table', False)
            if chromo['revision_table']:
                tbl = chromo['resource_name'].replace('__revisions', '')
                if tbl not in chromos:
                    raise RecombinantException(
                        'Revision resource tbale "%s" is trying to reference a '
                        'non-existant resource "%s"' %
                        (chromo['resource_name'], tbl))
                chromos[tbl]['revisions_pointer'] = chromo['resource_name']
            chromo['excel_template'] = chromo.get('excel_template', True)
            chromo['create_form'] = chromo.get('create_form', False)
            chromo['edit_form'] = chromo.get('edit_form', False)
            chromo['edit_using__id'] = chromo.get('edit_using__id', False)
            chromo['excel_vertical'] = chromo.get('excel_vertical', False)
            chromo['stately_records'] = False
            for f in chromo['fields']:
                if f['datastore_id'] != 'record_state':
                    continue
                if (
                    'choices' not in f or
                    'active' not in f['choices'] or
                    'draft' not in f['choices']
                ):
                    raise RecombinantException(
                        'record_state field must have "active" and "draft" choices')
                chromo['stately_records'] = True
            chromos[chromo['resource_name']] = chromo
            resource_definitions[chromo['resource_name']] = url
            if 'published_resource_id' in chromo:
                published_resource_definitions[chromo['published_resource_id']] = {
                    'url': url, 'resource_name': chromo['resource_name']}
            if 'triggers' in chromo:
                for trigger in chromo['triggers']:
                    if isinstance(trigger, dict):
                        for trigger_name in trigger:
                            if trigger_name in trigger_definitions:
                                raise RecombinantException(
                                    'Recombinant database trigger "%s" is already '
                                    'defined for "%s" in %s. Cannot be '
                                    'redefined in %s.' %
                                    (trigger_name,
                                     trigger_definitions[
                                         trigger_name]['resource_name'],
                                     trigger_definitions[
                                         trigger_name]['url'], url))
                            trigger_definitions[trigger_name] = {
                                'url': url, 'resource_name': chromo['resource_name']}

    return chromos, genos


def _load_tables_module_path(url: str) -> Tuple[
        Optional[Dict[str, Any]], Optional[str]]:
    """
    Given a path like "ckanext.spatialx:my_definition.json"
    find the second part relative to the import path of the first

    returns geno, path if found and None, None if not found
    """
    module, file_name = url.split(':', 1)
    try:
        m = importlib.import_module(module)
    except ImportError:
        return None, None
    p = m.__path__[0]
    p = os.path.join(p, file_name)
    if os.path.exists(p):
        return load.load(open(p)), p
    return None, None


def _load_tables_url(url: str) -> Optional[Dict[str, Any]]:
    try:
        res = urlopen(url)
        tables = res.read()
    except URLError:
        raise RecombinantException(
            "Could not find recombinant.definitions json config file: %s" % url)
    return load.loads(tables, url)
