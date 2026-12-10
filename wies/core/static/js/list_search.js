"use strict";

/**
 * Searches a paginated, server-rendered list as you type. Markup:
 *
 *   <nldd-search-field data-list-search="<list url>"
 *                      data-list-search-target="<selector to swap>">
 *
 * The server answers ``<list url>?zoek=<term>`` with the list for that term.
 * On the server, not in the page: the page holds only the first rows.
 */

var DELAY_MS = 250;
var timer = null;

/** The list url for ``term``; the bare url for an empty term. */
function searchUrl(base, term) {
  var needle = (term || "").trim();
  return needle ? base + "?zoek=" + encodeURIComponent(needle) : base;
}

function onInput(event) {
  var field = window.wiesClosestInPath(event, "[data-list-search]");
  if (!field || !window.htmx) return;
  clearTimeout(timer);
  timer = setTimeout(function () {
    window.htmx.ajax("GET", searchUrl(field.dataset.listSearch, field.value), {
      target: field.dataset.listSearchTarget,
      swap: "innerHTML",
    });
  }, DELAY_MS);
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { searchUrl: searchUrl };
} else {
  document.addEventListener("input", onInput);
}
