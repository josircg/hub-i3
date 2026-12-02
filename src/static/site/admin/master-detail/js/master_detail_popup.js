/* Runs inside the modal iframe after a Concept is saved or deleted: tells the Schema form what happened. */
(function () {
  'use strict';

  const node = document.getElementById('master-detail-data');
  if (!node || window.parent === window) {
    return;
  }
  const data = JSON.parse(node.textContent);
  data.source = 'master-detail';
  window.parent.postMessage(data, window.location.origin);
})();
