import click
import os
import csv
import sys
import json
import re
import logging
from contextlib import contextmanager
from pathlib import Path
from openpyxl.formula import Tokenizer
import sqlalchemy as sa

from typing import Dict, List, Any, Optional, TextIO
from ckan.types import ErrorDict
from ckanext.recombinant.types import RecombinantChromoDict

from ckan.logic import ValidationError
from ckan.plugins import plugin_loaded
from ckan.plugins.toolkit import get_action
from ckanapi import LocalCKAN, NotFound
from ckanext.datastore.helpers import is_valid_field_name
from ckanext.datastore.backend import DatastoreBackend
from ckanext.datastore.backend.postgres import DatastorePostgresqlBackend

from ckanext.recombinant.tables import (
    get_dataset_type_for_resource_name,
    get_dataset_types,
    get_chromo,
    get_geno,
    get_target_datasets,
    get_resource_names,
    get_reference_tables_sql,
)
from ckanext.recombinant.read_csv import csv_data_batch
from ckanext.recombinant.write_excel import excel_template
from ckanext.recombinant.logic import _update_triggers
from ckanext.recombinant.errors import RecombinantFieldError

try:
    # type_ignore_reason: not in image stack
    from ckanext.xloader.command import XloaderCmd  # type: ignore
    HAS_XLOADER = True  # type: ignore
except ImportError:
    HAS_XLOADER = False  # type: ignore


BOM = "\N{bom}"
DATASTORE_PAGINATE = 10000  # max records for single datastore query


@contextmanager
def suppress_logging(logger_name: str):
    """
    Suppresses logging for a given logger name. Restores
    it to its original state afterwards.
    """
    logger = logging.getLogger(logger_name)
    old_level = logger.level

    try:
        logger.setLevel(logging.CRITICAL)
        yield
    finally:
        logger.setLevel(old_level)


@contextmanager
def error_outputter(error_file: Optional[TextIO] = None,
                    output_file_format: Optional[str] = 'jsonl'):
    """
    Output CSV loading errors to a file or stderr.
    """
    if error_file:
        outf = error_file
        outf.write(BOM)
    else:
        outf = sys.stderr
    try:
        csv_writer = csv.writer(outf) if output_file_format == 'csv' else None
        wrote_header = False

        def _write_error(org_name: str, error: ErrorDict, data: Dict[str, Any]):
            nonlocal wrote_header

            if output_file_format == 'csv' and csv_writer:
                if not wrote_header:
                    csv_writer.writerow([
                        'org_name',
                        'errors',
                        *data.keys(),
                    ])
                    wrote_header = True

                csv_writer.writerow([
                    org_name,
                    error,
                    *data.values(),
                ])
            else:
                outf.write(json.dumps({
                    'org_name': org_name,
                    'errors': error,
                    'record': data,
                }) + '\n')

            outf.flush()

        yield _write_error
    finally:
        if error_file:
            outf.close()


def get_commands():
    return recombinant


@click.group(short_help="Recombinant table management commands")
def recombinant():
    """Recombinant table management commands.
    """
    pass


def _check_matching_brackets(formula: str):
    """
    Checks for balanced brackets.
    """
    lefts = [(t.start(), 1) for t in
             re.finditer(r"\[", formula)]
    rights = [(t.start(), -1) for t in
              re.finditer(r"\]", formula)]
    if len(lefts) < len(rights):
        raise RecombinantFieldError(
            'Encountered missing opening bracket [')
    if len(lefts) > len(rights):
        raise RecombinantFieldError(
            'Encountered missing closing bracket ]')

    lefts = [(t.start(), 1) for t in
             re.finditer(r"\{", formula)]
    rights = [(t.start(), -1) for t in
              re.finditer(r"\}", formula)]
    if len(lefts) < len(rights):
        raise RecombinantFieldError(
            'Encountered missing opening bracket {')
    if len(lefts) > len(rights):
        raise RecombinantFieldError(
            'Encountered missing closing bracket }')

    lefts = [(t.start(), 1) for t in
             re.finditer(r"\(", formula)]
    rights = [(t.start(), -1) for t in
              re.finditer(r"\)", formula)]
    if len(lefts) < len(rights):
        raise RecombinantFieldError(
            'Encountered missing opening bracket (')
    if len(lefts) > len(rights):
        raise RecombinantFieldError(
            'Encountered missing closing bracket )')


@recombinant.command(
        short_help="Checks Excel formulae for basic syntax errors.")
@click.argument("dataset_type", required=False)
@click.argument("datastore_id", required=False)
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
def check_excel_syntax(dataset_type: Optional[str] = None,
                       datastore_id: Optional[str] = None,
                       verbose: bool = False):
    """
    Check Excel formulae for basic syntax errors.
    Checks excel_error_formula and excel_required_formula.

    Full Usage:\n
        recombinant check-excel-syntax [DATASET_TYPE [DATASTORE_ID]]
    """
    types = [dataset_type] if dataset_type else get_dataset_types()
    for dtype in types:
        geno = get_geno(dtype)
        if verbose:
            click.echo('Checking Excel formulae for type: %s' % dtype)
        for resource in geno.get('resources', []):
            if verbose:
                click.echo('Checking Excel formulae for resource: %s' %
                           resource['resource_name'])
            for field in resource.get('fields', []):
                if datastore_id and field['datastore_id'] != datastore_id:
                    continue
                if 'excel_error_formula' in field:
                    formula = Tokenizer(field['excel_error_formula'])
                    errors = False
                    for f in formula.items:
                        try:
                            _check_matching_brackets(f.value)
                        except RecombinantFieldError as e:
                            errors = True
                            click.echo('%s:%s.%s - excel_error_formula syntax BAD' %
                                       (dtype, resource['resource_name'],
                                        field['datastore_id']))
                            click.echo('\t%s' % e)
                    if not errors and verbose:
                        click.echo('%s:%s.%s - excel_error_formula syntax OK' %
                                   (dtype, resource['resource_name'],
                                    field['datastore_id']))
                if 'excel_required_formula' in field:
                    formula = Tokenizer(field['excel_required_formula'])
                    errors = False
                    for f in formula.items:
                        try:
                            _check_matching_brackets(f.value)
                        except RecombinantFieldError as e:
                            errors = True
                            click.echo('%s:%s.%s - excel_required_formula syntax BAD' %
                                       (dtype, resource['resource_name'],
                                        field['datastore_id']))
                            click.echo('\t%s' % e)
                    if not errors and verbose:
                        click.echo('%s:%s.%s - excel_required_formula syntax OK' %
                                   (dtype, resource['resource_name'],
                                    field['datastore_id']))


@recombinant.command(
        short_help="Display some information about the "
                   "status of recombinant datasets.")
@click.argument("dataset_type", required=False)
@click.argument("org_name", required=False)
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
def show(dataset_type: Optional[str] = None,
         org_name: Optional[str] = None,
         verbose: bool = False):
    """
    Display some information about the status of recombinant datasets

    Full Usage:\n
        recombinant show [DATASET_TYPE [ORG_NAME]]
    """
    _show(dataset_type, org_name, verbose=verbose)


@recombinant.command(short_help="Create and update triggers.")
@click.argument("dataset_type", required=False, nargs=-1)
@click.option(
    "-a",
    "--all-types",
    is_flag=True,
    help="All dataset types/resource names",
)
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
def create_triggers(dataset_type: Optional[List[str]] = None,
                    all_types: bool = False,
                    verbose: bool = False):
    """
    Create and update triggers

    Full Usage:\n
        recombinant create-triggers (-a | DATASET_TYPE ...)
    """
    _create_triggers(dataset_type, all_types, verbose=verbose)


@recombinant.command(
        short_help="Delete datastore tables and packages "
                   "for empty recombinant resources.")
@click.argument("dataset_type", required=False, nargs=-1)
@click.option(
    "-a",
    "--all-types",
    is_flag=True,
    help="All dataset types/resource names",
)
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
@click.option('-L', '--no-log-suppression', is_flag=True,
              type=click.BOOL, help='Do not suppress the python logs.')
def remove_empty(dataset_type: Optional[List[str]] = None,
                 all_types: bool = False,
                 verbose: bool = False,
                 no_log_suppression: bool = False):
    """
    Delete datastore tables and packages for empty recombinant resources

    Full Usage:\n
        recombinant remove-empty (-a | DATASET_TYPE ...)
    """
    if no_log_suppression:
        _remove_empty(dataset_type, all_types, verbose=verbose)
        return

    with (
        suppress_logging('ckanext.activity.logic.action'),
        suppress_logging('ckanext.validation.plugin'),
        suppress_logging('ckanext.datastore.logic.action'),
        suppress_logging('ckanext.datastore.backend.postgres')
    ):
        _remove_empty(dataset_type, all_types, verbose=verbose)


@recombinant.command(
        short_help="Triggers recombinant update for recombinant resources.")
@click.argument("dataset_type", required=False, nargs=-1)
@click.option(
    "-a",
    "--all-types",
    is_flag=True,
    help="All dataset types/resource names",
)
@click.option(
    "-f",
    "--force-update",
    is_flag=True,
    help="Force update of tables (required for changes to only primary keys/indexes)",
)
@click.option(
    "-d",
    "--delete-fields",
    is_flag=True,
    help="Deletes fields that are no longer in the Schema (requires --force-update)",
)
@click.option(
    "-D",
    "--dataset",
    help="A dataset ID to update all resource tables for."
)
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
@click.option('-L', '--no-log-suppression', is_flag=True,
              type=click.BOOL, help='Do not suppress the python logs.')
def update(dataset_type: Optional[List[str]] = None,
           all_types: bool = False,
           force_update: bool = False,
           delete_fields: bool = False,
           dataset: Optional[str] = None,
           verbose: bool = False,
           no_log_suppression: bool = False):
    """
    Triggers recombinant update for recombinant resources

    Full Usage:\n
        recombinant update (-a | DATASET_TYPE ...) [-f]
    """
    if no_log_suppression:
        _update(dataset_type, all_types, force_update, delete_fields,
                dataset_id=dataset, verbose=verbose)
        return

    with (
        suppress_logging('ckanext.activity.logic.action'),
        suppress_logging('ckanext.validation.plugin'),
        suppress_logging('ckanext.datastore.logic.action'),
        suppress_logging('ckanext.datastore.backend.postgres')
    ):
        _update(dataset_type, all_types, force_update, delete_fields,
                dataset_id=dataset, verbose=verbose)


@recombinant.command(short_help="Delete recombinant datasets and all their data.")
@click.argument("dataset_type", required=False, nargs=-1)
@click.option(
    "-a",
    "--all-types",
    is_flag=True,
    help="All dataset types/resource names",
)
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
@click.option('-L', '--no-log-suppression', is_flag=True,
              type=click.BOOL, help='Do not suppress the python logs.')
def delete(dataset_type: Optional[List[str]] = None,
           all_types: bool = False,
           verbose: bool = False,
           no_log_suppression: bool = False):
    """
    Delete recombinant datasets and all their data

    Full Usage:\n
        recombinant delete (-a | DATASET_TYPE ...)
    """
    if no_log_suppression:
        _delete(dataset_type, all_types, verbose=verbose)
        return

    with (
        suppress_logging('ckanext.activity.logic.action'),
        suppress_logging('ckanext.validation.plugin'),
        suppress_logging('ckanext.datastore.logic.action'),
        suppress_logging('ckanext.datastore.backend.postgres')
    ):
        _delete(dataset_type, all_types, verbose=verbose)


@recombinant.command(
        short_help="Load CSV file(s) rows into recombinant resources datastore.")
@click.argument("csv_file", type=click.File('r'), nargs=-1)
@click.option('-r', '--resource-name',
              help='Resource name to import the CSV file into.')
@click.option('-o', '--organization',
              help='Only load records for this organization. (e.g. tbs-sct)')
@click.option('-f', '--flag', multiple=True,
              help='Flags the loading context with variable names. These values '
                   'are passed into the datastore_app_context temp session table')
@click.option('-s', '--skip-validation', is_flag=True,
              help='Skip all pSQL validation.')
@click.option('-E', '--error-file', type=click.File('w'),
              help='Output CSV or JSONL file for errors instead of stderr')
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
@click.option('-i', '--insert', is_flag=True,
              type=click.BOOL, help='Insert records (do not update existing).')
@click.option('-L', '--no-log-suppression', is_flag=True,
              type=click.BOOL, help='Do not suppress the python logs.')
def load_csv(csv_file: List[TextIO],
             resource_name: str = '',
             organization: str = '',
             flag: Optional[List[str]] = None,
             skip_validation: Optional[bool] = False,
             error_file: Optional[TextIO] = None,
             verbose: bool = False,
             insert: bool = False,
             no_log_suppression: bool = False):
    """
    Load CSV file(s) rows into recombinant resources datastore


    Full Usage:\n
        recombinant load-csv CSV_FILE ...

    If --organization is NOT passed, all organizations present in the file
    will be processed, unless if the file follows a format of <org>.<type>.csv
    """
    if len(csv_file) > 1 and resource_name:
        raise click.ClickException('Cannot define --resource-name with multiple files')
    if len(csv_file) > 1 and organization:
        raise click.ClickException('Cannot define --organization with multiple files')
    output_file_format = None
    if error_file:
        output_file_format = Path(error_file.name).suffix[1:].lower()
        if output_file_format not in ['csv', 'jsonl']:
            raise click.ClickException(
                'Only csv and jsonl are supported for --error-file')
    flags = ['recombinant_import']  # always have a default flag
    if flag:
        if 'recombinant_import' in flag:
            raise click.ClickException(
                'Cannot redefine default flag "recombinant_import"')
        flags += flag
    for _f in flags:
        if not is_valid_field_name(_f) or ' ' in _f:
            raise click.ClickException('Invalid flag name "%s" for pSQL column' % _f)
    if skip_validation:
        flags.append('skip_validation')

    if no_log_suppression:
        _load_csv_files(csv_file, resource_name, organization, flags,
                        error_file, output_file_format, verbose,
                        method='insert' if insert else None)
        return

    with (
        suppress_logging('ckanext.activity.logic.action'),
        suppress_logging('ckanext.validation.plugin'),
        suppress_logging('ckanext.datastore.logic.action'),
        suppress_logging('ckanext.datastore.backend.postgres')
    ):
        _load_csv_files(csv_file, resource_name, organization, flags,
                        error_file, output_file_format, verbose,
                        method='insert' if insert else None)


@recombinant.command(
        short_help="Output all datastore data to CSV for given resource names.")
@click.argument("resource_name", required=False, nargs=-1)
@click.option(
    "-a",
    "--all-types",
    is_flag=True,
    help="All dataset types/resource names",
)
@click.option(
    "-d",
    "--output-dir",
    default=None,
    required=True,
    help="Save CSV files to DIR/RESOURCE_NAME.csv instead of streaming to STDOUT",
)
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
def combine(resource_name: Optional[List[str]],
            all_types: bool = False,
            output_dir: Optional[str] = None,
            verbose: bool = False):
    """
    Output all datastore data to CSV for given resource names

    Full Usage:\n
        recombinant combine (-a | RESOURCE_NAME ...) [-d DIR ]
    """
    _combine_csv(output_dir, resource_name, all_types, verbose=verbose)


@recombinant.command(short_help="Output configured target datasets.")
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
def target_datasets(verbose: bool = False):
    """
    Find the RecombinantPlugin instance and output its
    configured target datasets (e.g., ['ati', 'pd', ...])

    Full Usage:\n
        recombinant target-datasets
    """
    _target_datasets(verbose=verbose)


@recombinant.command(short_help="Output dataset types of recombinant resources.")
@click.argument("dataset_type", required=False, nargs=-1)
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
def dataset_types(dataset_type: Optional[List[str]] = None,
                  verbose: bool = False):
    """
    Output dataset types of recombinant resources

    Full Usage:\n
        recombinant dataset-types [DATASET_TYPE ...]
    """
    _dataset_types(dataset_type, verbose=verbose)


@recombinant.command(
        short_help="Low-level command to remove "
                   "datasets with missing datastore tables.")
@click.argument("dataset_type", nargs=-1)
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
@click.option('-L', '--no-log-suppression', is_flag=True,
              type=click.BOOL, help='Do not suppress the python logs.')
def remove_broken(dataset_type: List[str],
                  verbose: bool = False,
                  no_log_suppression: bool = False):
    """
    Low-level command to remove datasets with missing datastore tables

    Full Usage:\n
        recombinant remove-broken DATASET_TYPE ...
    """
    if no_log_suppression:
        _remove_broken(dataset_type, verbose=verbose)
        return

    with (
        suppress_logging('ckanext.activity.logic.action'),
        suppress_logging('ckanext.validation.plugin'),
        suppress_logging('ckanext.datastore.logic.action'),
        suppress_logging('ckanext.datastore.backend.postgres')
    ):
        _remove_broken(dataset_type, verbose=verbose)


@recombinant.command(
        short_help="Low-level command to run triggers on datasets' datastore tables.")
@click.argument("dataset_type", nargs=-1)
@click.option("-a", "--all-types", is_flag=True,
              type=click.BOOL, help="All dataset types/resource names")
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
def run_triggers(dataset_type: List[str],
                 all_types: bool = False,
                 verbose: bool = False):
    """
    Low-level command to run triggers on datasets' datastore tables

    Full Usage:\n
        recombinant run-triggers DATASET_TYPE ...
    """
    _run_triggers(dataset_type, all_types=all_types, verbose=verbose)


@recombinant.command(
        short_help="Output the recombinant excel template to a file path.")
@click.argument("dataset_type")
@click.argument("org_name")
@click.argument("output_file")
@click.option('-v', '--verbose', is_flag=True,
              type=click.BOOL, help='Increase verbosity.')
def template(dataset_type: str,
             org_name: str,
             output_file: str,
             verbose: bool = False):
    """
    Output the recombinant excel template to a file path

    Full Usage:\n
        recombinant DATASET_TYPE ORG_NAME OUTPUT_FILE
    """
    _template(dataset_type, org_name, output_file, verbose=verbose)


def _get_orgs() -> List[str]:
    lc = LocalCKAN()
    return lc.action.organization_list()


def _get_packages(dataset_type: str,
                  orgs: List[str],
                  ignore_errors: bool = False) -> List[Dict[str, Any]]:
    lc = LocalCKAN()
    packages = []
    for o in orgs:
        try:
            result = lc.action.recombinant_show(
                dataset_type=dataset_type,
                owner_org=o,
                ignore_errors=ignore_errors)
            packages.append(result)
        except NotFound:
            continue
    return packages


def _show(dataset_type: Optional[str],
          org_name: Optional[str],
          verbose: bool = False):
    """
    Display some information about the status of recombinant datasets
    """
    orgs = [org_name] if org_name else _get_orgs()
    types = [dataset_type] if dataset_type else get_dataset_types()

    for dtype in types:
        click.echo('{geno[title]} ({dtype})'.format(
            geno=get_geno(dtype), dtype=dtype).encode('utf-8'))

        packages = _get_packages(dtype, orgs)
        if dataset_type:
            for p in packages:
                click.echo(p['owner_org'])
                if 'error' in p:
                    click.echo('  *** {p[error]}'.format(p=p))
                elif not p['metadata_correct']:
                    click.echo('  ! metadata needs to be updated')
                for r in p['resources']:
                    click.echo(' - id:{r[id]} {r[name]}'.format(r=r))
                    if 'error' in r:
                        click.echo('    *** {r[error]}'.format(r=r))
                    else:
                        click.echo('rows:{r[datastore_rows]}'.format(r=r))
                        if not r['datastore_correct']:
                            click.echo('   ! datastore needs to be updated')
                        if not r['metadata_correct']:
                            click.echo('   ! metadata needs to be updated')

        click.echo(' > %d orgs with %d records found' % (
            len(orgs), len(packages)))
        need_update = sum(1 for p in packages if not p['all_correct'])
        if need_update:
            click.echo(' --> %d need to be updated' % need_update)


def _update(dataset_types: Optional[List[str]],
            all_types: bool = False,
            force_update: bool = False,
            delete_fields: bool = False,
            dataset_id: Optional[str] = None,
            verbose: bool = False):
    """
    Triggers recombinant update for recombinant resources
    """
    orgs = _get_orgs()
    lc = LocalCKAN()
    if dataset_id:
        dataset_dict = lc.action.package_show(id=dataset_id)
        click.echo('%s %s updating single dataset %s' % (
            dataset_dict['type'],
            dataset_dict['organization']['name'],
            dataset_id))
        lc.action.recombinant_update(
            owner_org=dataset_dict['organization']['name'],
            dataset_type=dataset_dict['type'],
            dataset_id=dataset_id,
            force_update=force_update,
            delete_fields=delete_fields)
        return
    for dtype in _expand_dataset_types(dataset_types, all_types):
        packages = _get_packages(dtype, orgs)
        existing = dict((p['owner_org'], p) for p in packages)
        for o in orgs:
            if o in existing:
                if existing[o]['all_correct']:
                    if not force_update:
                        continue
                click.echo('%s %s updating' % (dtype, o))
                lc.action.recombinant_update(
                    owner_org=o, dataset_type=dtype,
                    force_update=force_update,
                    delete_fields=delete_fields)


def _expand_dataset_types(dataset_types: Optional[List[str]],
                          all_types: bool = False) -> List[str]:
    if all_types:
        return get_dataset_types()
    if isinstance(dataset_types, str):
        return [dataset_types]
    if not dataset_types:
        return []
    return dataset_types


def _expand_resource_names(resource_names: Optional[List[str]],
                           all_types: bool = False) -> List[str]:
    if all_types:
        return get_resource_names()
    if isinstance(resource_names, str):
        return [resource_names]
    if not resource_names:
        return []
    return resource_names


def _create_triggers(dataset_types: Optional[List[str]],
                     all_types: bool = False,
                     verbose: bool = False):
    """
    Create and update triggers
    """
    lc = LocalCKAN()
    for dtype in _expand_dataset_types(dataset_types, all_types):
        geno = get_geno(dtype)
        if seqs := geno.get('datastore_create_sequences'):
            lc = LocalCKAN()
            for seq in seqs.keys():
                lc.action.datastore_sequence_create(name=seq, if_not_exists=True)
        for chromo in geno['resources']:
            trigger_names = _update_triggers(lc, chromo, geno)
            if verbose:
                click.echo('Updated triggers for %s:' % chromo['resource_name'])
                for tt, tns in trigger_names.items():
                    for tn in tns:
                        click.echo('    %s [  %s  ]' % (tn, tt))


def _remove_empty(dataset_types: Optional[List[str]],
                  all_types: bool = False,
                  verbose: bool = False):
    """
    Delete datastore tables and packages for empty recombinant resources
    """
    orgs = _get_orgs()
    lc = LocalCKAN()
    for dtype in _expand_dataset_types(dataset_types, all_types):
        packages = _get_packages(dtype, orgs)
        for p in packages:
            if not any(r['datastore_rows'] for r in p['resources']):
                click.echo('deleting %s %s' % (dtype, p['owner_org']))
                for r in p['resources']:
                    try:
                        lc.action.datastore_delete(
                            force=True,
                            resource_id=r['id'])
                    except NotFound:
                        pass
                lc.action.package_delete(id=p['id'])


def _delete(dataset_types: Optional[List[str]],
            all_types: bool = False,
            verbose: bool = False):
    """
    Delete recombinant datasets and all their data
    """
    orgs = _get_orgs()
    lc = LocalCKAN()
    for dtype in _expand_dataset_types(dataset_types, all_types):
        packages = _get_packages(dtype, orgs, ignore_errors=True)
        for p in packages:
            click.echo('deleting %s %s' % (dtype, p['owner_org']))
            for r in p['resources']:
                try:
                    lc.action.datastore_delete(
                        force=True,
                        resource_id=r['id'])
                except NotFound:
                    pass
                except ValidationError as e:
                    click.echo('failed %s %s -- %s' % (
                        dtype, p['owner_org'],
                        str(e.error_dict)), err=True)
            lc.action.package_delete(id=p['id'])


def _load_csv_files(csv_file_names: List[TextIO],
                    resource_name: str = '',
                    organization: str = '',
                    flags: Optional[List[str]] = None,
                    error_file: Optional[TextIO] = None,
                    output_file_format: Optional[str] = None,
                    verbose: bool = False,
                    method: Optional[str] = None) -> int:
    """
    Load CSV file(s) rows into recombinant resources datastore
    """
    errs = 0
    for n in csv_file_names:
        # pass click.File prop
        errs |= _load_one_csv_file(n.name, resource_name,
                                   organization, flags, error_file,
                                   output_file_format, verbose, method)
    return errs  # exit code return


def _load_one_csv_file(name: str, resource_name: str = '',
                       organization: str = '',
                       flags: Optional[List[str]] = None,
                       error_file: Optional[TextIO] = None,
                       output_file_format: Optional[str] = 'jsonl',
                       verbose: bool = False,
                       method: Optional[str] = None) -> int:
    """
    Load CSV file rows into recombinant resources datastore
    """
    if verbose:
        if error_file:
            click.echo('Writing error outputs to %s' % error_file.name)
        else:
            click.echo('Writing error outputs to stderr')

    _path, csv_name = os.path.split(name)
    assert csv_name.endswith('.csv'), csv_name
    if not resource_name:
        # get the resource name and possible org name from the filename
        # this would be in the format of <org>.<type>.csv
        resource_name = csv_name[:-4]
        if '.' in resource_name:
            organization, resource_name = tuple(resource_name.split('.'))
    click.echo('Resource name: %s' % resource_name)
    if organization:
        click.echo('Organization name: %s' % organization)
    chromo = get_chromo(resource_name)

    dataset_type = chromo['dataset_type']
    if not method:
        method = 'upsert' if chromo.get('datastore_primary_key') else 'insert'
    lc = LocalCKAN(context={'datastore_app_context_flags': flags} if flags else {})
    error_count = 0
    bad_record_count = 0
    skipped_orgs = 0

    dynamic_fields = [
        'owner_org',
        'owner_org_title',
        'record_created',
        'record_modified',
        'user_modified'
    ]
    if 'csv_org_extras' in chromo:
        dynamic_fields += chromo['csv_org_extras']
    dynamic_fields += [f['datastore_id'] for f in chromo['fields'] if
                       f.get('published_resource_computed_field', False)]
    if method == 'insert' and not chromo['edit_using__id']:
        dynamic_fields.append('_id')
    if '_id' in dynamic_fields and chromo['edit_using__id']:
        dynamic_fields.remove('_id')
    # always expect the _id column if inserting with edit_using__id
    strict = chromo['edit_using__id'] and method == 'insert'

    with error_outputter(error_file, output_file_format) as write_error:
        for org_name, records in csv_data_batch(name, chromo,
                                                ignore_fields=dynamic_fields,
                                                strict=strict):
            if not org_name and not organization:
                click.echo('could not find any org!')
                return 1
            if not org_name and organization:
                org_name = organization
            elif organization and org_name != organization:
                skipped_orgs += 1
                continue
            results = lc.action.package_search(
                q='type:%s AND organization:%s' % (dataset_type, org_name),
                include_private=True,
                rows=2,
                extras={'__RECOMBINANT_CONTEXT__': True})['results']

            if not results:
                lc.action.recombinant_create(dataset_type=dataset_type,
                                             owner_org=org_name)
                results = lc.action.package_search(
                    q='type:%s AND organization:%s' % (dataset_type, org_name),
                    include_private=True,
                    rows=2,
                    extras={'__RECOMBINANT_CONTEXT__': True})['results']

            if len(results) > 1:
                click.echo('type:%s organization:%s multiple found!' % (
                    dataset_type, org_name))
                return 1

            for res in results[0]['resources']:
                if res['name'] == resource_name:
                    break
            else:
                click.echo('type:%s organization:%s missing resource:%s' % (
                    dataset_type, org_name, resource_name))
                return 1

            # convert list values to lists
            list_fields = [f['datastore_id'] for f in chromo['fields'] if
                           f['datastore_type'] == '_text' and
                           not f.get('published_resource_computed_field')]
            if list_fields:
                for r in records:
                    for k in list_fields:
                        if not r[k]:
                            r[k] = []
                        else:
                            r[k] = r[k].split(',')

            click.echo('- %s %s' % (org_name, len(records)))

            # remove any dynamic fields
            for r in records:
                for e in dynamic_fields:
                    if e not in r:
                        continue
                    del r[e]

            offset = 0
            while offset < len(records):
                try:
                    lc.action.datastore_upsert(
                        method=method,
                        resource_id=res['id'],
                        records=records[offset:])
                except ValidationError as err:
                    if 'records_row' not in err.error_dict:
                        raise
                    # type_ignore_reason: incomplete typing
                    bad = int(err.error_dict['records_row'])  # type: ignore
                    bad_record_count += 1
                    # type_ignore_reason: incomplete typing
                    if isinstance(err.error_dict['records'][0], dict):  # type: ignore
                        error_count += sum(
                            len(v) for v in
                            err.error_dict['records'][0].values())  # type: ignore
                    else:
                        # generic psql errors
                        error_count += len(err.error_dict['records'])  # type: ignore

                    # write errors to output
                    # type_ignore_reason: incomplete typing
                    write_error(org_name,  # type: ignore
                                err.error_dict['records'][0],  # type: ignore
                                records[offset + bad])

                    # retry records that passed validation
                    good = records[offset: offset+bad]
                    if good:
                        lc.action.datastore_upsert(
                            method=method,
                            resource_id=res['id'],
                            records=good)
                    offset += bad + 1  # skip and continue
                else:
                    break

    if verbose and organization and skipped_orgs:
        click.echo('Skipped %s organizations that did not match %s...' % (
            skipped_orgs, organization))
    if error_count:
        click.echo('Finished with %s error(s) across %s invalid record(s)' %
                   (error_count, bad_record_count))
        if error_file:
            click.echo('See %s for error(s)!' % error_file.name)
    else:
        click.echo('Finished without errors')

    return 2 if error_count else 0  # exit code return


def _combine_csv(target_dir: Optional[str],
                 resource_names: Optional[List[str]],
                 all_types: bool = False,
                 verbose: bool = False):
    """
    Output all datastore data to CSV for given resource names
    """
    if not target_dir:
        click.echo('target_dir is not defined')
        return 1
    if not os.path.isdir(target_dir):
        click.echo('"{0}" is not a directory'.format(target_dir))
        return 1

    orgs = _get_orgs()
    lc = LocalCKAN()
    for resource_name in _expand_resource_names(resource_names, all_types):
        if verbose:
            click.echo("Combining {resource_name} resources "
                       "into csv file: {file}".format(
                           resource_name=resource_name,
                           file=os.path.join(target_dir, resource_name + '.csv')))
        if target_dir:
            outf = open(os.path.join(target_dir,
                                     resource_name + '.csv'), 'w', encoding='utf-8')
        else:
            outf = sys.stdout
        outf.write(BOM)
        dataset_type = get_dataset_type_for_resource_name(resource_name)
        if not dataset_type:
            if verbose:
                click.echo("Failed to get dataset type!!!")
            continue
        if verbose:
            click.echo("Writing packages of type {dataset_type} "
                       "into csv file: {file}".format(
                           dataset_type=dataset_type,
                           file=os.path.join(target_dir, resource_name + '.csv')))
        _write_one_csv(
            lc,
            _get_packages(dataset_type, orgs),
            get_chromo(resource_name),
            outf)

        if target_dir:
            outf.close()


def _write_one_csv(lc: LocalCKAN,
                   pkgs: List[Dict[str, Any]],
                   chromo: RecombinantChromoDict,
                   outfile: TextIO):
    out = csv.writer(outfile)
    column_ids = \
        (['_id'] if chromo.get('edit_using__id') else []) + \
        [f['datastore_id'] for f in chromo['fields'] if
            not f.get('published_resource_computed_field')] + \
        chromo.get('csv_org_extras', []) + \
        ['owner_org', 'owner_org_title']
    out.writerow(column_ids)

    for pkg in pkgs:
        for res in pkg['resources']:
            if res['name'] == chromo['resource_name']:
                break
        else:
            click.echo('resource {0} not found for {1}'.format(
                chromo['resource_name'], pkg['owner_org']))
            continue

        # default org extras
        org_extras = {
            'owner_org': pkg['owner_org'],
            'owner_org_title': pkg['org_title'],
        }
        if chromo.get('csv_org_extras'):
            org = lc.action.organization_show(id=pkg['owner_org'])
            for ename in chromo.get('csv_org_extras', []):
                org_extras[ename] = ''
                if ename in org:
                    org_extras[ename] = org[ename]
                elif 'extras' in org:
                    for e in org['extras']:
                        if e['key'] == ename:
                            org_extras[ename] = e['value']
                            break

        offs = 0
        while True:
            try:
                result = lc.action.datastore_search(
                    offset=offs,
                    limit=DATASTORE_PAGINATE,
                    sort='_id',
                    resource_id=res['id'],
                )
                records = result['records']
            except NotFound:
                click.echo('resource {0} table missing for {1}'.format(
                    chromo['resource_name'], pkg['owner_org']))
                break

            for record in records:
                record.update(org_extras)
                try:
                    row = [str('' if record[col] is None else
                               ','.join(record[col]) if
                               isinstance(record[col], list) else
                               record[col]) for col in column_ids]
                    out.writerow(['\r\n'.join(col.splitlines()) for col in row])
                except KeyError:
                    click.echo('resource {0} table missing keys for {1}'.format(
                        chromo['resource_name'], pkg['owner_org']))
                    break

            if len(records) < DATASTORE_PAGINATE:
                break
            offs += DATASTORE_PAGINATE


def _remove_broken(target_datasets: List[str],
                   verbose: bool = False):
    """
    Low-level command to remove datasets with missing datastore tables
    """
    lc = LocalCKAN()
    for dtype in target_datasets:
        datasets = lc.action.package_search(q="type:%s" % dtype,
                                            include_private=True,
                                            rows=5000,
                                            extras={'__RECOMBINANT_CONTEXT__': True})
        for d in datasets['results']:
            for r in d['resources']:
                try:
                    lc.action.datastore_search(resource_id=r['id'], limit=0)
                except NotFound:
                    click.echo('removing %s %s' % (d['name'], d['title']))
                    lc.action.resource_delete(id=r['id'])
                    lc.action.package_delete(id=d['id'])
                    break


def _run_triggers(target_datasets: List[str],
                  all_types: bool = False,
                  verbose: bool = False):
    """
    Low-level command to run triggers on datasets' datastore tables
    """
    lc = LocalCKAN()
    for dtype in _expand_dataset_types(target_datasets, all_types):
        datasets = lc.action.package_search(q="type:%s" % dtype,
                                            include_private=True,
                                            rows=5000,
                                            extras={'__RECOMBINANT_CONTEXT__': True})
        for d in datasets['results']:
            for r in d['resources']:
                try:
                    results = lc.action.datastore_run_triggers(resource_id=r['id'])
                    click.echo(' '.join([r['name'],
                                         d['owner_org'],
                                         d['organization']['name'],
                                         'updated', str(results), 'records']))
                except ValidationError as e:
                    click.echo(' '.join([r['name'],
                                         d['owner_org'],
                                         d['organization']['name'],
                                         'failed', str(e.error_dict)]), err=True)


def _target_datasets(verbose: bool = False):
    """
    Find the RecombinantPlugin instance and output its
    configured target datasets (e.g., ['ati', 'pd', ...])
    """
    click.echo(' '.join(get_target_datasets()))


def _dataset_types(dataset_types: Optional[List[str]],
                   verbose: bool = False):
    """
    Output dataset types of recombinant resources
    """
    for t in _expand_dataset_types(dataset_types, all_types=False):
        click.echo(t + ': ' + ' '.join(
            c['resource_name'] for c in get_geno(t)['resources']))


def _template(dataset_type: str,
              org_name: str,
              output_file: str,
              verbose: bool = False):
    """
    Output the recombinant excel template to a file path
    """
    lc = LocalCKAN()
    org = lc.action.organization_show(id=org_name)
    tmpl, _cfields = excel_template(dataset_type, org)
    with open(output_file, 'w') as out:
        # type_ignore_reason: incomplete typing
        tmpl.save(out)  # type: ignore


@recombinant.command(short_help="Run all the sql scripts "
                                "from recombinant.reference_definitions")
def create_ref_tables():
    """
    Run all the sql scripts from recombinant.reference_definitions
    """
    queries = get_reference_tables_sql()
    if not queries:
        raise click.ClickException(
            'Unable to generate SQL queries. Check recombinant.reference_definitions')
    # type_ignore_reason: incomplete typing
    backend: DatastorePostgresqlBackend = DatastoreBackend.\
        get_active_backend()  # type: ignore
    with backend._get_write_engine().begin() as connection:
        connection.execute(sa.text(queries))
    click.echo('Done!')


@recombinant.command(short_help="Run XLoader for combined resources")
@click.option('-r', '--resource-name', type=click.STRING,
              help='A Recombinant resource name', required=False)
def refresh_combined_resource_tables(resource_name: Optional[str] = None):
    """
    Runs combined resource IDs into the XLoader queue,
    forcing table regeneration for any updated schemas.
    """
    if not HAS_XLOADER:
        raise click.ClickException('XLoader is not installed')
    if not plugin_loaded('xloader'):
        raise click.ClickException('XLoader is installed, but not in active plugins')
    resource_names = []
    if resource_name is None:
        resource_names = _expand_resource_names(resource_names, all_types=True)
    else:
        resource_names = [resource_name]
    # type_ignore_reason: checked with HAS_XLOADER
    xloader_cmd = XloaderCmd()  # type: ignore
    for r in resource_names:
        chromo = get_chromo(r)
        if chromo.get('published_resource_id'):
            click.echo('(%s): XLoadering resource ID "%s"' %
                       (r, chromo['published_resource_id']))
            try:
                res_dict = get_action('resource_show')(
                    {'ignore_auth': True}, {'id': chromo['published_resource_id']})
            except NotFound:
                click.echo('Resource "%s" does not exist. Skipping...' %
                           chromo['published_resource_id'])
                continue
            user = get_action('get_site_user')({'ignore_auth': True}, {})
            xloader_cmd._submit_resource(res_dict, user, sync=True,
                                         force_table_regen=True)
