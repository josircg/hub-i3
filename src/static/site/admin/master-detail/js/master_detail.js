/* Master-detail on the admin change form: the detail rows are edited in a modal that frames the detail admin. */
(function () {
  'use strict';

  const HIGHLIGHT_MS = 1600;
  const root = document.getElementById('master-detail');
  if (!root) {
    return;
  }

  const dialog = root.querySelector('.md-modal');
  const frame = dialog.querySelector('iframe');
  const title = dialog.querySelector('.md-modal__title');
  const tbody = root.querySelector('tbody');
  const rowTemplate = root.querySelector('template');
  const emptyNotice = root.querySelector('.md-empty');
  const lang = document.documentElement.lang || undefined;

  function openModal(kind, url) {
    title.textContent = root.dataset['title' + kind];
    dialog.classList.toggle('md-modal--sm', kind === 'Delete');
    frame.src = url;
    if (!dialog.open) {
      dialog.showModal();
    }
  }

  function closeModal() {
    if (dialog.open) {
      dialog.close();
    }
    frame.removeAttribute('src');
  }

  function refreshEmptyNotice() {
    emptyNotice.hidden = tbody.children.length > 0;
    tbody.closest('table').hidden = tbody.children.length === 0;
  }

  function fillRow(row, data) {
    const tag = row.querySelector('.md-tag');
    row.dataset.pk = data.pk;
    row.querySelector('.md-concept').textContent = data.concept;
    row.querySelector('.md-parent').textContent = data.parent_concept;
    tag.textContent = data.active ? tag.dataset.yes : tag.dataset.no;
    tag.classList.toggle('md-tag--off', !data.active);
  }

  function highlight(row) {
    row.classList.add('md-row--highlight');
    setTimeout(function () {
      row.classList.remove('md-row--highlight');
    }, HIGHLIGHT_MS);
  }

  function findRow(pk) {
    return tbody.querySelector('tr[data-pk="' + pk + '"]');
  }

  function insertSorted(row) {
    const concept = row.querySelector('.md-concept').textContent;
    const next = Array.prototype.find.call(tbody.children, function (other) {
      return other.querySelector('.md-concept').textContent.localeCompare(concept, lang) > 0;
    });
    tbody.insertBefore(row, next || null);
  }

  function addRow(data) {
    const row = rowTemplate.content.firstElementChild.cloneNode(true);
    fillRow(row, data);
    row.dataset.urlChange = row.dataset.urlChange.replace('__pk__', data.pk);
    row.dataset.urlDelete = row.dataset.urlDelete.replace('__pk__', data.pk);
    insertSorted(row);
    return row;
  }

  function onSaved(data) {
    const row = data.action === 'add' ? addRow(data) : findRow(data.pk);
    if (data.action === 'change' && row) {
      fillRow(row, data);
      tbody.removeChild(row);
      insertSorted(row);
    }
    closeModal();
    refreshEmptyNotice();
    if (row) {
      highlight(row);
    }
  }

  function onDeleted(data) {
    const row = findRow(data.pk);
    if (row) {
      row.remove();
    }
    closeModal();
    refreshEmptyNotice();
  }

  window.addEventListener('message', function (event) {
    const data = event.data;
    if (event.origin !== window.location.origin || event.source !== frame.contentWindow) {
      return;
    }
    if (!data || data.source !== 'master-detail') {
      return;
    }
    if (data.action === 'delete') {
      onDeleted(data);
    } else {
      onSaved(data);
    }
  });

  root.addEventListener('click', function (event) {
    const button = event.target.closest('[data-md-action]');
    if (!button || button.disabled) {
      return;
    }
    const row = button.closest('tr');
    switch (button.dataset.mdAction) {
      case 'add':
        openModal('Add', root.dataset.urlAdd);
        break;
      case 'change':
        openModal('Change', row.dataset.urlChange);
        break;
      case 'delete':
        openModal('Delete', row.dataset.urlDelete);
        break;
      case 'close':
        closeModal();
        break;
    }
  });

  // Click on the backdrop closes the modal.
  dialog.addEventListener('click', function (event) {
    if (event.target === dialog) {
      closeModal();
    }
  });

  // ESC pressed while the focus is inside the (same-origin) iframe.
  frame.addEventListener('load', function () {
    const doc = frame.contentDocument;
    if (doc) {
      doc.addEventListener('keydown', function (event) {
        if (event.key === 'Escape') {
          closeModal();
        }
      });
    }
  });

  refreshEmptyNotice();
})();
