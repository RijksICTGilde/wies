const { describe, it } = require("node:test");
const assert = require("node:assert/strict");
const {
  toggleLongText,
  toggleCard,
  toggleFolded,
  dismiss,
} = require("../wies/core/static/js/ui_handlers.js");

// ─── Fake DOM ────────────────────────────────────────────────
//
// Only what the toggles touch. The point of these tests is that the selectors
// keep matching the markup the templates render: toggle-long-text once looked
// for a wrapper class no template produced, so the button did nothing at all
// and no test noticed (#693).

// `className` holds one or more classes; a tag name (nldd-rich-text) stands
// in as a class, since the fake matches selectors on classes only.
function element(className, options) {
  const opts = options || {};
  return {
    className: className,
    classList: {
      owner: null,
      contains(name) {
        return this.owner.className.split(" ").includes(name);
      },
      toggle(name, force) {
        const names = this.owner.className.split(" ").filter((n) => n !== name);
        if (force) names.push(name);
        this.owner.className = names.join(" ");
      },
    },
    hidden: opts.hidden === true,
    attributes: {},
    parent: null,
    children: opts.children || [],
    setAttribute(name, value) {
      this.attributes[name] = value;
    },
    getAttribute(name) {
      return name in this.attributes ? this.attributes[name] : null;
    },
    toggleAttribute(name, force) {
      if (force) this.attributes[name] = "";
      else delete this.attributes[name];
    },
    hasAttribute(name) {
      return name in this.attributes;
    },
    closest(selector) {
      const wanted = selector.replace(".", "");
      let node = this;
      while (node) {
        if (hasClass(node, wanted)) return node;
        node = node.parent;
      }
      return null;
    },
    querySelector(selector) {
      const wanted = selector.replace(".", "");
      return descendants(this).find((n) => hasClass(n, wanted)) || null;
    },
    querySelectorAll(selector) {
      const wanted = selector.replace(".", "");
      return descendants(this).filter((n) => hasClass(n, wanted));
    },
  };
}

function hasClass(node, name) {
  return node.className.split(" ").includes(name);
}

function descendants(node) {
  return node.children.flatMap((child) => [child, ...descendants(child)]);
}

function tree(root) {
  root.classList.owner = root;
  for (const child of root.children) {
    child.parent = root;
    tree(child);
  }
  return root;
}

// The markup of forms/displays/textarea.html: the rendered text, collapsed by
// a class on the wrapper, with the toggle beside it.
function longText() {
  const toggle = element("inline-edit-show-more");
  const wrapper = tree(
    element("wies-long-text wies-long-text--collapsed", {
      children: [element("nldd-rich-text"), toggle],
    }),
  );
  return { wrapper, toggle };
}

// The markup of parts/colleague_assignment_cards.html: a preview and a
// details block, one of them hidden, inside one cv entry.
function cvEntry() {
  const preview = element("wies-cv__preview");
  const more = element("wies-cv__more", { hidden: true });
  const toggle = element("wies-cv__toggle");
  const entry = tree(
    element("wies-cv__item", { children: [preview, more, toggle] }),
  );
  return { entry, preview, more, toggle };
}

// The markup of user_admin.html: open access requests, the ones past the
// first one folded away, with the toggle under the list.
function foldedList() {
  const shown = element("nldd-card");
  const extras = [
    element("nldd-card wies-foldable__extra", { hidden: true }),
    element("nldd-card wies-foldable__extra", { hidden: true }),
  ];
  const toggle = element("nldd-button");
  tree(
    element("wies-foldable", {
      children: [
        element("nldd-container", { children: [shown, ...extras] }),
        toggle,
      ],
    }),
  );
  return { shown, extras, toggle };
}

describe("toggle-folded (access requests past the first one)", () => {
  it("unfolds the hidden items and folds them back", () => {
    const { shown, extras, toggle } = foldedList();

    toggleFolded(toggle);
    assert.ok(extras.every((e) => !e.hidden));
    assert.ok(!shown.hidden);

    toggleFolded(toggle);
    assert.ok(extras.every((e) => e.hidden));
    assert.ok(!shown.hidden);
  });

  it("says what it will do and what it did", () => {
    const { toggle } = foldedList();

    toggleFolded(toggle);
    assert.equal(toggle.getAttribute("text"), "Minder tonen");
    assert.equal(toggle.getAttribute("start-icon"), "chevron-up");
    assert.ok(toggle.hasAttribute("expanded"));

    toggleFolded(toggle);
    assert.equal(toggle.getAttribute("text"), "Meer tonen");
    assert.ok(!toggle.hasAttribute("expanded"));
  });
});

describe("toggle-long-text (a description folded to its first lines)", () => {
  it("lifts the collapse", () => {
    const { wrapper, toggle } = longText();

    toggleLongText(toggle);

    assert.ok(!wrapper.classList.contains("wies-long-text--collapsed"));
  });

  it("folds it back on a second click", () => {
    const { wrapper, toggle } = longText();

    toggleLongText(toggle);
    toggleLongText(toggle);

    assert.ok(wrapper.classList.contains("wies-long-text--collapsed"));
  });

  it("says what it will do and what it did", () => {
    const { toggle } = longText();

    toggleLongText(toggle);
    assert.equal(toggle.getAttribute("text"), "Toon minder");
    assert.equal(toggle.getAttribute("start-icon"), "chevron-up");
    // nldd-button forwards `expanded` as aria-expanded: a screen reader has to
    // hear the state, not just the label.
    assert.ok(
      toggle.hasAttribute("expanded"),
      "expanded should be set when open",
    );

    toggleLongText(toggle);
    assert.equal(toggle.getAttribute("text"), "Toon meer");
    assert.equal(toggle.getAttribute("start-icon"), "chevron-down");
    assert.ok(
      !toggle.hasAttribute("expanded"),
      "expanded should be dropped when closed",
    );
  });

  it("does nothing when the toggle sits outside the wrapper it expects", () => {
    // The regression itself: a toggle whose markup does not match returns
    // quietly instead of throwing, so only an assertion like this catches it.
    const stray = element("inline-edit-show-more");

    assert.doesNotThrow(() => toggleLongText(stray));
    assert.equal(stray.getAttribute("text"), null);
  });
});

describe("toggle-card (an opdracht entry in a colleague's cv list)", () => {
  it("opens the details and hides the preview", () => {
    const { preview, more, toggle } = cvEntry();

    toggleCard(toggle);

    assert.equal(more.hidden, false);
    assert.equal(preview.hidden, true);
    assert.equal(toggle.getAttribute("text"), "Toon minder");
    assert.ok(toggle.hasAttribute("expanded"));
  });

  it("closes again and restores the preview", () => {
    const { preview, more, toggle } = cvEntry();

    toggleCard(toggle);
    toggleCard(toggle);

    assert.equal(more.hidden, true);
    assert.equal(preview.hidden, false);
    assert.equal(toggle.getAttribute("text"), "Toon meer");
    assert.ok(!toggle.hasAttribute("expanded"));
  });

  it("keeps the accessible name starting with the visible text", () => {
    const { toggle } = cvEntry();
    toggle.setAttribute("data-toggle-object", "taken bij Zaaksysteem");
    toggle.setAttribute("accessible-label", "Toon meer taken bij Zaaksysteem");

    toggleCard(toggle);
    assert.equal(
      toggle.getAttribute("accessible-label"),
      "Toon minder taken bij Zaaksysteem",
    );

    toggleCard(toggle);
    assert.equal(
      toggle.getAttribute("accessible-label"),
      "Toon meer taken bij Zaaksysteem",
    );
  });
});

// The banner on Wie zit waar? (placements.html) and an nldd-notification.
function dismissible(cookie) {
  const el = element("nldd-banner");
  if (cookie) el.setAttribute("data-dismiss-cookie", cookie);
  el.removed = false;
  el.remove = function () {
    this.removed = true;
  };
  const heading = element("h1");
  heading.focused = false;
  heading.focus = function () {
    this.focused = true;
  };
  const doc = {
    cookie: "",
    location: { protocol: "https:" },
    querySelector: (selector) => (selector === "h1" ? heading : null),
  };
  return { el, heading, doc };
}

describe("dismiss (a banner or notification closed by its own button)", () => {
  it("remembers a banner with a cookie, so the server leaves it out", () => {
    const { el, doc } = dismissible("wies_missing_opdrachten_dismissed");

    dismiss(el, doc);

    assert.ok(el.removed);
    assert.match(doc.cookie, /^wies_missing_opdrachten_dismissed=1; /);
    assert.match(doc.cookie, /max-age=31536000/);
    assert.match(doc.cookie, /; Secure$/);
  });

  it("sends the focus to the heading instead of letting it drop to <body>", () => {
    const { el, heading, doc } = dismissible(
      "wies_missing_opdrachten_dismissed",
    );

    dismiss(el, doc);

    assert.ok(heading.focused);
    assert.equal(heading.getAttribute("tabindex"), "-1");
  });

  it("sets the cookie without Secure over plain http, where the browser would refuse it", () => {
    const { el, doc } = dismissible("wies_missing_opdrachten_dismissed");
    doc.location.protocol = "http:";

    dismiss(el, doc);

    assert.doesNotMatch(doc.cookie, /Secure/);
  });

  it("only removes a notification without a cookie", () => {
    const { el, heading, doc } = dismissible(null);

    dismiss(el, doc);

    assert.ok(el.removed);
    assert.equal(doc.cookie, "");
    assert.ok(!heading.focused);
  });
});
