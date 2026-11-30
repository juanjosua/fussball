// Page changes without a full reload: links and forms on this site are fetched in the background and only the page
// body is swapped, so the browser keeps its place (no white flash, no reloading styles and images). The address bar
// and back/forward buttons work as usual. Without JavaScript every link and form still works the normal way.
(function () {
  "use strict";
  if (!window.fetch || !window.history || !window.DOMParser) return;
  var bar = document.createElement("div");
  bar.id = "boost-bar";
  bar.style.cssText = "position:fixed;top:0;left:0;height:3px;width:0;background:#efb226;z-index:9999;transition:width .2s, opacity .3s;opacity:0";
  document.documentElement.appendChild(bar);
  var busy = false;

  function progress(on) {
    bar.style.opacity = on ? "1" : "0";
    bar.style.width = on ? "70%" : "100%";
    if (!on) setTimeout(function () { bar.style.width = "0"; }, 300);
  }

  function sameSite(url) {
    try { var u = new URL(url, location.href); return u.origin === location.origin; } catch (e) { return false; }
  }

  function runScripts(root) {
    root.querySelectorAll("script").forEach(function (old) {
      var s = document.createElement("script");
      for (var i = 0; i < old.attributes.length; i++) s.setAttribute(old.attributes[i].name, old.attributes[i].value);
      s.textContent = old.textContent;
      old.parentNode.replaceChild(s, old);
    });
  }

  function swap(html, url, push, keepScroll) {
    var doc = new DOMParser().parseFromString(html, "text/html");
    if (!doc.body) { location.href = url; return; }
    document.title = doc.title;
    document.body.innerHTML = doc.body.innerHTML;
    runScripts(document.body);
    if (push) history.pushState({ boosted: true }, "", url);
    var hash = new URL(url, location.href).hash;
    if (hash && document.querySelector(hash)) document.querySelector(hash).scrollIntoView();
    else if (!keepScroll) window.scrollTo(0, 0);
    document.dispatchEvent(new Event("boost:load"));
  }

  function go(url, opts, push) {
    if (busy) return;
    busy = true;
    progress(true);
    var before = location.pathname;
    fetch(url, Object.assign({ credentials: "same-origin", headers: { "X-Boost": "1" } }, opts || {}))
      .then(function (r) {
        var type = r.headers.get("content-type") || "";
        if (type.indexOf("text/html") === -1) { location.href = r.url; return; }  // a file or something else: let the browser handle it
        return r.text().then(function (html) {
          var landed = new URL(r.url);
          var post = opts && opts.method === "POST";
          // a POST that answered without redirecting (an error page): keep the address bar, the POST URL isn't a page
          if (post && !r.redirected) { swap(html, location.href, false, false); return; }
          swap(html, r.url, push, landed.pathname === before && post);
        });
      })
      .catch(function () { location.href = url; })
      .then(function () { busy = false; progress(false); });
  }

  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest("a");
    if (!a || !a.href || a.target || a.hasAttribute("download") || !sameSite(a.href)) return;
    var u = new URL(a.href);
    if (u.pathname === location.pathname && u.search === location.search && u.hash) return;  // a jump within the page
    if (/\.(png|jpg|svg|pdf|zip|json|csv)$/i.test(u.pathname)) return;
    e.preventDefault();
    go(a.href, null, true);
  });

  document.addEventListener("submit", function (e) {
    if (e.defaultPrevented) return;  // e.g. a confirm() said no
    var f = e.target;
    var action = f.getAttribute("action") || location.href;
    if (!sameSite(action) || f.target) return;
    e.preventDefault();
    var data = new FormData(f);
    if (e.submitter && e.submitter.name) data.append(e.submitter.name, e.submitter.value);
    var method = (f.getAttribute("method") || "get").toUpperCase();
    if (method === "GET") {
      var u = new URL(action, location.href);
      u.search = new URLSearchParams(data).toString();
      go(u.toString(), null, true);
    } else {
      go(new URL(action, location.href).toString(), { method: "POST", body: new URLSearchParams(data) }, true);
    }
  });

  window.addEventListener("popstate", function () { go(location.href, null, false); });
})();
