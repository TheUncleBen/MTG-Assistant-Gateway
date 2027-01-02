(function () {
  "use strict";
  var B = window.Bridge, $ = B.$, texts = {}, showing = "";
  var SIZES = "(max-width: 520px) 92vw, 400px";
  function rules(uid, name, head) {
    var t = $("dtext"), key = uid || ("name:" + name), lead = head ? head + "\n\n" : "";
    function say(text, wait) { t.className = wait ? "text wait" : "text"; B.mana(t, text); }
    showing = key;
    if (texts[key]) { say(texts[key]); return; }
    say(lead + "Loading the rules text…", true);
    fetch(uid ? "https://api.scryfall.com/cards/" + encodeURIComponent(uid)
      : "https://api.scryfall.com/cards/named?exact=" + encodeURIComponent(name), { credentials: "omit", headers: { Accept: "application/json" } })
      .then(function (res) { return res.json(); })
      .then(function (j) {
        var faces = Array.isArray(j.card_faces) && j.card_faces.length ? j.card_faces : [j];
        var text = faces.map(function (f) {
          var top = (f.name || "") + (f.mana_cost ? "  " + f.mana_cost : "") + "\n" + (f.type_line || "");
          var pt = f.power != null ? "\n" + f.power + "/" + f.toughness : (f.loyalty != null ? "\nLoyalty " + f.loyalty : "");
          return top + "\n\n" + (f.oracle_text || "") + pt;
        }).join("\n\n— — —\n\n");
        if (j.object === "error") text = lead + String(j.details || "Scryfall has no text for this card.");
        texts[key] = text;
        if (showing === key) { say(text); B.reportSize(); }
      })
      .catch(function () {
        if (showing === key) { say(lead + "The rules text could not be loaded (no connection to Scryfall)."); B.reportSize(); }
      });
  }
  B.view = function (v) {
    $("dname").textContent = v.title;
    B.mana($("dcap"), v.facts.filter(Boolean).join(" · "));
    var img = B.picture(v.pics[0], "big", v.pics[1], { sizes: SIZES, large: v.pics[2] }), link = B.el("a", "link", "Open on Scryfall");
    img.loading = "eager";
    $("dpic").replaceChildren(img);
    link.href = "#";
    link.onclick = function (e) {
      e.preventDefault();
      B.openLink(v.link || (v.uid ? "https://scryfall.com/card/" + encodeURIComponent(v.uid)
        : "https://scryfall.com/search?q=" + encodeURIComponent("!\"" + v.name + "\"")), function (m) { B.setStatus(m, ""); });
    };
    $("dacts").replaceChildren(link);
    if (v.button) $("dacts").appendChild(v.button);
    rules(v.uid, v.name, v.head);
    $("detail").classList.remove("hidden");
    $("card").classList.add("viewing");
    $("back").focus();
    B.reportSize();
  };
  B.closeView = function () {
    showing = "";
    $("detail").classList.add("hidden");
    $("card").classList.remove("viewing");
    B.reportSize();
  };
  $("back").prepend(B.icon("back"));
  $("back").onclick = B.closeView;
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") B.closeView(); });
})();
