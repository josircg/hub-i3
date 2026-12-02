/* Autocomplete widgets that depend on another field: sends the value of that field as an extra query parameter. */
(function () {
  'use strict';

  const $ = django.jQuery;

  // data-autocomplete-depends: JSON object {query parameter: selector of the field that gives its value}.
  function initDependent(element) {
    const depends = JSON.parse(element.dataset.autocompleteDepends);

    $(element).select2('destroy');
    $(element).select2({
      ajax: {
        data: (params) => {
          const data = {
            term: params.term,
            page: params.page,
            app_label: element.dataset.appLabel,
            model_name: element.dataset.modelName,
            field_name: element.dataset.fieldName
          };
          Object.entries(depends).forEach(([param, selector]) => {
            data[param] = $(selector).val();
          });
          return data;
        }
      }
    });

    // The options depend on the other field, so a new value invalidates the current choice.
    Object.values(depends).forEach((selector) => {
      $(selector).on('change', () => $(element).val(null).trigger('change'));
    });
  }

  $(function () {
    $('.admin-autocomplete[data-autocomplete-depends]').not('[name*=__prefix__]').each(function () {
      initDependent(this);
    });
  });
})();
