// Delegated UI handlers: the CSP blocks inline handlers. Never skips on
// defaultPrevented — htmx cancels the native event on everything it drives.

(function () {
  // Under Node (js_tests) there is no document to bind to: export the toggles
  // and dismiss, which are pure DOM manipulation, and skip the listeners. They are the part
  // that silently stopped matching its markup once (#693).
  var testing = typeof module !== "undefined" && module.exports;

  // Both signals are needed. A referrer alone does not distinguish "previous
  // page in this tab" from "opener in another tab": ctrl- or middle-clicking an
  // internal link (the footer's Veelgestelde vragen, say) gives a same-origin
  // referrer in a tab with no history, and back() then does nothing at all. And
  // history.length alone does not help either, since a page opened fresh still
  // reports 2. Together they cover all three cases.
  function goBack() {
    var from = document.referrer;
    var sameOrigin = from && new URL(from).origin === window.location.origin;
    if (sameOrigin && window.history.length > 1) window.history.back();
    else window.location.assign("/");
  }

  // Long free text (#576): rendered Markdown in one block, collapsed by a
  // class on the wrapper. The toggle is an nldd-button, so its text, icon and
  // state are set via attributes.
  function toggleLongText(toggle) {
    var wrapper = toggle.closest(".wies-long-text");
    if (!wrapper) return;
    var expanded = !wrapper.classList.contains("wies-long-text--collapsed");
    wrapper.classList.toggle("wies-long-text--collapsed", expanded);
    toggle.setAttribute("text", expanded ? "Toon meer" : "Toon minder");
    toggle.setAttribute("start-icon", expanded ? "chevron-down" : "chevron-up");
    // nldd-button forwards `expanded` as aria-expanded on its inner button.
    toggle.toggleAttribute("expanded", !expanded);
  }

  // "Toon meer" on an opdracht entry in a colleague's cv list unfolds the role
  // description. Nothing around it is clickable, so the click needs no guard.
  function toggleCard(el) {
    var entry = el.closest(".wies-cv__item");
    var more = entry && entry.querySelector(".wies-cv__more");
    if (!more) return;
    var open = more.hidden;
    more.hidden = !open;
    var preview = entry.querySelector(".wies-cv__preview");
    if (preview) preview.hidden = open;
    var text = open ? "Toon minder" : "Toon meer";
    el.toggleAttribute("expanded", open);
    el.setAttribute("start-icon", open ? "chevron-up" : "chevron-down");
    el.setAttribute("text", text);
    // The accessible name has to start with the visible text, or a voice
    // command saying what is on screen does not reach the button.
    var object = el.getAttribute("data-toggle-object");
    if (object) el.setAttribute("accessible-label", text + " " + object);
  }

  // "Meer tonen" under a short list unfolds the items past the first few and
  // folds them back; the focus stays on the toggle.
  function toggleFolded(toggle) {
    var wrapper = toggle.closest(".wies-foldable");
    if (!wrapper) return;
    var open = !toggle.hasAttribute("expanded");
    var extras = wrapper.querySelectorAll(".wies-foldable__extra");
    for (var i = 0; i < extras.length; i++) extras[i].hidden = !open;
    toggle.toggleAttribute("expanded", open);
    toggle.setAttribute("text", open ? "Minder tonen" : "Meer tonen");
    toggle.setAttribute("start-icon", open ? "chevron-up" : "chevron-down");
  }

  // nldd-notification and nldd-banner announce their dismissal but do not
  // remove themselves. A banner with data-dismiss-cookie stays away: the
  // server leaves it out while the cookie is set.
  function dismiss(el, doc) {
    var cookie = el.getAttribute("data-dismiss-cookie");
    if (cookie) {
      var secure = doc.location.protocol === "https:" ? "; Secure" : "";
      doc.cookie =
        cookie + "=1; max-age=31536000; path=/; SameSite=Lax" + secure;
    }
    // The close button had focus; without a new target it falls to <body>.
    var heading = cookie && doc.querySelector("h1");
    el.remove();
    if (heading) {
      heading.setAttribute("tabindex", "-1");
      heading.focus();
    }
  }

  var CLICK_ACTIONS = {
    "history-back": goBack,
    "toggle-long-text": toggleLongText,
    "toggle-card": toggleCard,
    "toggle-folded": toggleFolded,
  };

  if (testing) {
    module.exports = {
      toggleLongText: toggleLongText,
      toggleCard: toggleCard,
      toggleFolded: toggleFolded,
      dismiss: dismiss,
    };
    return;
  }

  function closestFrom(event, selector) {
    var target = event.target;
    return target && target.closest ? target.closest(selector) : null;
  }

  // Plain forms only: htmx fires its request from its own submit listener,
  // which runs before this one. Use hx-confirm there.
  document.addEventListener("submit", function (event) {
    var form = closestFrom(event, "form[data-confirm]");
    if (form && !window.confirm(form.getAttribute("data-confirm"))) {
      event.preventDefault();
    }
  });

  var INTERACTIVE = "a, button, [href], [hx-get], [hx-post], [data-action]";

  document.addEventListener("click", function (event) {
    var el = closestFrom(event, "[data-action]");
    if (!el) return;
    // An element carrying an action may wrap a link or button; that inner
    // click is its own and must not also trigger the outer action.
    var inner = closestFrom(event, INTERACTIVE);
    if (inner && inner !== el && el.contains(inner)) return;
    var action = CLICK_ACTIONS[el.getAttribute("data-action")];
    if (action) action(el);
  });

  // nldd-top-navigation-bar fires back-click only when it has no back-href; with
  // one it navigates itself. The information pages are reached from the footer of
  // any page, so a fixed href would send you somewhere you have not been.
  document.addEventListener("back-click", goBack);

  document.addEventListener("dismiss", function (event) {
    var el = window.wiesClosestInPath(event, "nldd-notification, nldd-banner");
    if (el) dismiss(el, document);
  });
})();
