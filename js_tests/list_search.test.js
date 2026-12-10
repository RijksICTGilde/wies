const { describe, it } = require("node:test");
const assert = require("node:assert/strict");
const { searchUrl } = require("../wies/core/static/js/list_search.js");

describe("searchUrl", () => {
  it("asks for the trimmed term", () => {
    assert.equal(
      searchUrl("/beheer/opdrachtrollen/", "  data "),
      "/beheer/opdrachtrollen/?zoek=data",
    );
  });

  it("encodes the term", () => {
    assert.equal(searchUrl("/l/", "a&b c"), "/l/?zoek=a%26b%20c");
  });

  it("asks for the whole list without a term", () => {
    assert.equal(searchUrl("/l/", "   "), "/l/");
    assert.equal(searchUrl("/l/", undefined), "/l/");
  });
});
