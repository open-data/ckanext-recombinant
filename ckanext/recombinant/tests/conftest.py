from pytest import Session
from ckan.tests.helpers import reset_db
from ckan.lib.search import clear_all

from ckan import model
from ckan.plugins import plugin_loaded
from ckanext.recombinant.cli import _create_triggers
from ckan.cli.db import _run_migrations
from ckanapi import LocalCKAN


try:
    from ckanext.validation.model import (
        create_tables as validation_create_tables,
        tables_exist as validation_tables_exist
    )
    HAS_VALIDATION_PLUGIN = True
except ImportError:
    HAS_VALIDATION_PLUGIN = False
    pass

try:
    from ckanext.security.model import db_setup as security_db_setup
    HAS_SECURITY_PLUGIN = True
except ImportError:
    HAS_SECURITY_PLUGIN = False
    pass


def pytest_collection_finish(session: Session) -> None:
    print("--- Performing global setup before all tests ---")

    print('Running Recombinant plugin migrations...')
    try:
        _run_migrations('recombinant')
    except Exception:
        pass

    print('Refreshing database...')
    reset_db()
    clear_all()

    if HAS_VALIDATION_PLUGIN and not validation_tables_exist():
        print('Creating ckanext-validation tables...')
        validation_create_tables()

    if HAS_SECURITY_PLUGIN:
        print('Creating ckanext-security tables...')
        security_db_setup()

    if plugin_loaded('activity'):
        print('Running Activity plugin migrations...')
        _run_migrations('activity')

    print('Creating some testing database trigger functions...')
    lc = LocalCKAN()

    lc.action.datastore_function_create(
        name='required_error',
        or_replace=True,
        arguments=[
            {'argname': 'value', 'argtype': 'text'},
            {'argname': 'field_name', 'argtype': 'text'}],
        rettype='_text',
        definition='''
    BEGIN
        IF (value = '') IS NOT FALSE THEN
            RETURN ARRAY[[field_name,
            'This field must not be empty']];
        END IF;
        RETURN NULL;
    END;
        ''')
    lc.action.datastore_function_create(
        name='required_error',
        or_replace=True,
        arguments=[
            {'argname': 'value', 'argtype': '_text'},
            {'argname': 'field_name', 'argtype': 'text'}],
        rettype='_text',
        definition='''
    BEGIN
        IF value IS NULL OR value = '{}' THEN
            return ARRAY[[field_name,
            'This field must not be empty']];
        END IF;
        RETURN NULL;
    END;
        ''')
    lc.action.datastore_function_create(
        name='required_error',
        or_replace=True,
        arguments=[
            {'argname': 'value', 'argtype': 'date'},
            {'argname': 'field_name', 'argtype': 'text'}],
        rettype='_text',
        definition='''
    BEGIN
        IF value IS NULL THEN
            RETURN ARRAY[[field_name,
            'This field must not be empty']];
        END IF;
        RETURN NULL;
    END;
        ''')
    lc.action.datastore_function_create(
        name='required_error',
        or_replace=True,
        arguments=[
            {'argname': 'value', 'argtype': 'numeric'},
            {'argname': 'field_name', 'argtype': 'text'}],
        rettype='_text',
        definition='''
    BEGIN
        IF value IS NULL THEN
            RETURN ARRAY[[field_name,
            'This field must not be empty']];
        END IF;
        RETURN NULL;
    END;
        ''')
    lc.action.datastore_function_create(
        name='required_error',
        or_replace=True,
        arguments=[
            {'argname': 'value', 'argtype': 'int4'},
            {'argname': 'field_name', 'argtype': 'text'}],
        rettype='_text',
        definition='''
    BEGIN
        IF value IS NULL THEN
            RETURN ARRAY[[field_name,
            'This field must not be empty']];
        END IF;
        RETURN NULL;
    END;
        ''')
    lc.action.datastore_function_create(
        name='required_error',
        or_replace=True,
        arguments=[
            {'argname': 'value', 'argtype': 'money'},
            {'argname': 'field_name', 'argtype': 'text'}],
        rettype='_text',
        definition='''
    BEGIN
        IF value IS NULL THEN
            RETURN ARRAY[[field_name,
            'This field must not be empty']];
        END IF;
        RETURN NULL;
    END;
        ''')
    lc.action.datastore_function_create(
        name='required_error',
        or_replace=True,
        arguments=[
            {'argname': 'value', 'argtype': 'boolean'},
            {'argname': 'field_name', 'argtype': 'text'}],
        rettype='_text',
        definition='''
    BEGIN
        IF value IS NULL THEN
            RETURN ARRAY[[field_name,
            'This field must not be empty']];
        END IF;
        RETURN NULL;
    END;
        ''')

    print('Updating Recombinant database triggers...')
    _create_triggers(dataset_types=[], all_types=True)

    # commit initial migrations
    model.Session.commit()

    print('Running Recombinant plugin migrations...')
    try:
        _run_migrations('recombinant')
    except Exception:
        pass

    print('--- Setup complete ---')
