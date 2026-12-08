this.ckan.module('recombinant-revisions-diffs', function($){
  return {
    /* options object can be extended using data-module-* attributes */
    options : {
      locale: 'en',
      fields: [],
      left: {},
      right: {},
    },
    initialize: function (){
      const module = this;
      const maxTries = 35;
      let interval = false;
      let tries = 0;
      interval = setInterval(function(){
        const CHECK = module._('JS_I18N_LOADED');
        const LOCALE = module.options.locale;
        if( LOCALE == 'en' || CHECK != 'JS_I18N_LOADED' || tries > maxTries ){
          clearInterval(interval);
          interval = false;
          load_revisions_table(module, (LOCALE == 'en' || CHECK != 'JS_I18N_LOADED'));
          return;
        }
        tries++;
      }, 150);
    }
  };
});

function load_revisions_table(CKAN_MODULE, HAS_TRANSLATIONS){
  const _ = CKAN_MODULE._;
  const locale = CKAN_MODULE.options.locale;
  const fields = CKAN_MODULE.options.fields;
  const left = CKAN_MODULE.options.left;
  const right = CKAN_MODULE.options.right;

  const tableLanguage = {
    microdiff: {
      SEP: _(':'),
      CREATE: _('Added'),
      REMOVE: _('Removed'),
      CHANGE: _('Changed'),
    },
    table: {
      field: _('Field'),
      type: _('Change Type'),
      left: _('Original'),
      right: _('Modified'),
    },
  };

  const excludedFields = [
    '_id',
    '_full_text',
    'original_open_canada_id',
    'original_record_created',
    'original_record_modified',
    'original_user_modified',
    'revision_number',
  ];

  function filterFields(_obj){
    return Object.fromEntries(
      Object.entries(_obj).filter(function([key]){ return ! excludedFields.includes(key); })
    );
  }

  const changes = microdiff(filterFields(left), filterFields(right));
  const changeCounts = changes.reduce(function(_counts, _change){
    _counts[_change.type]++;
    return _counts;
  }, {
    CREATE: 0,
    CHANGE: 0,
    REMOVE: 0
  });
  const changedPaths = {};
  changes.forEach(function(_change){
    changedPaths[JSON.stringify(_change.path)] = _change.type;
  });

  function renderValue(_val, _exists){
    if( ! _exists ){
      return '';
    }
    if( _val !== null && typeof _val === 'object' ){
      return JSON.stringify(_val, null, 2);
    }
    return String(_val);
  }

  function renderTextDiff(_old, _new){
    const changes = Diff.diffWords(String(_old ?? ''), String(_new ?? ''));
    const leftValDOM = $('<div>', {class: 'recombinant-json-value'});
    const rightValDOM = $('<div>', {class: 'recombinant-json-value'});
    changes.forEach(function(_part){
      if( _part.added ){
        rightValDOM.append($('<ins>').text(_part.value));
      }else if( _part.removed ){
        leftValDOM.append($('<del>').text(_part.value));
      }else{
        leftValDOM.append(document.createTextNode(_part.value));
        rightValDOM.append(document.createTextNode(_part.value));
      }
    });
    return {leftValDOM, rightValDOM};
  }

  function renderObject(_obj, _compare, _path){
    if( typeof _path == 'undefined' || _path.length == 0 ){
      _path = [];
    }
    const container = $('<div class="recombinant-json-record">');
    fields.forEach(function([_key, _label]){
      const hasLeft = Object.prototype.hasOwnProperty.call(_obj, _key);
      const hasRight = Object.prototype.hasOwnProperty.call(_compare, _key);
      if( ! hasLeft && ! hasRight ){
        return;
      }
      const leftVal = _obj[_key];
      const rightVal = _compare[_key];
      const currentPath = [..._path, _key];
      const changeType = changedPaths[JSON.stringify(currentPath)];
      const row = $('<div>', {class: 'recombinant-json-property'});

      const leftDOM = $('<div>', {
        class: 'recombinant-json-inner recombinant-json-left'
      });

      const rightDOM = $('<div>', {
        class: 'recombinant-json-inner recombinant-json-right'
      });

      if( changeType === 'CHANGE' ){
        leftDOM.addClass('changed');
        rightDOM.addClass('changed');
      }else if( changeType === 'REMOVE' ){
        leftDOM.addClass('removed');
      }else if( changeType === 'CREATE' ){
        rightDOM.addClass('added');
      }

      leftDOM.append($('<div>', {class: 'recombinant-json-key'}).text(_label))
             .append($('<div>', {class: 'recombinant-json-value'}).text(renderValue(leftVal, hasLeft)));
      rightDOM.append($('<div>', {class: 'recombinant-json-key'}).text(_label))
              .append($('<div>', {class: 'recombinant-json-value'}).text(renderValue(rightVal, hasRight)));

      if( changeType === 'CHANGE' ){
        const textDiff = renderTextDiff(leftVal, rightVal);
        leftDOM.find('.recombinant-json-value').replaceWith(textDiff.leftValDOM);
        rightDOM.find('.recombinant-json-value').replaceWith(textDiff.rightValDOM);
      }

      row.append(leftDOM, rightDOM);
      container.append(row);
    });
    return container;
  }

  const viewer = $('#recombinant-revisions-viewer');
  if( typeof viewer != 'undefined' && viewer.length > 0 ){
    const summary = $('<div>', {class: 'recombinant-diff-summary'});
    summary.append(
      $('<span>', {class: 'recombinant-diff-create'}).text(tableLanguage.microdiff.CREATE + tableLanguage.microdiff.SEP + ' ' + changeCounts.CREATE),
      $('<span>', {class: 'recombinant-diff-change'}).text(tableLanguage.microdiff.CHANGE + tableLanguage.microdiff.SEP + ' ' + changeCounts.CHANGE),
      $('<span>', {class: 'recombinant-diff-remove'}).text(tableLanguage.microdiff.REMOVE + tableLanguage.microdiff.SEP + ' ' + changeCounts.REMOVE)
    );
    const comparison = renderObject(left, right);
    $(viewer).empty().append(summary, comparison);
  }
}
