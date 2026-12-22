// Restaurant websites: the small moving parts. Pages work without it; this only adds comfort.
(function () {
  "use strict";
  var calm = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  var $ = function (s, root) { return (root || document).querySelector(s); };
  var $$ = function (s, root) { return Array.prototype.slice.call((root || document).querySelectorAll(s)); };

  // ------------------------------------------------ header: shadow once the page scrolls
  var head = $("[data-head]");
  if (head) {
    var onScroll = function () { head.classList.toggle("scrolled", window.scrollY > 8); };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    // more links than fit in one row: use the menu button (the number of links differs per restaurant)
    var inner = $(".w-head-in", head);
    var fit = function () {
      head.classList.remove("w-compact");
      if (window.innerWidth > 900 && inner && inner.scrollWidth > inner.clientWidth + 1) head.classList.add("w-compact");
    };
    window.addEventListener("resize", fit);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(fit);
    fit();
  }

  // ------------------------------------------------ gentle reveal while scrolling, and counting numbers
  if (!calm && "IntersectionObserver" in window) {
    document.documentElement.classList.add("w-anim");
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (!e.isIntersecting) return;
        e.target.classList.add("in");
        $$("[data-count]", e.target).forEach(countUp);
        io.unobserve(e.target);
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
    $$(".w-reveal").forEach(function (el) { io.observe(el); });
  }
  function countUp(el) {
    var m = el.textContent.match(/^([^0-9]*)([0-9,]+)(.*)$/);
    if (!m) return;
    var end = parseInt(m[2].replace(/,/g, ""), 10), t0 = null;
    var step = function (t) {
      if (!t0) t0 = t;
      var k = Math.min(1, (t - t0) / 1100);
      el.textContent = m[1] + Math.round(end * (1 - Math.pow(1 - k, 3))).toLocaleString("en") + m[3];
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  // ------------------------------------------------ offer countdowns
  var ends = $$("[data-ends]");
  if (ends.length) {
    var tick = function () {
      ends.forEach(function (el) {
        var left = Math.max(0, Math.floor((new Date(el.dataset.ends) - new Date()) / 1000));
        var d = Math.floor(left / 86400), h = Math.floor(left % 86400 / 3600), mi = Math.floor(left % 3600 / 60), s = left % 60;
        var p = function (n) { return (n < 10 ? "0" : "") + n; };
        el.textContent = "⏳ " + el.dataset.label + " " + (d ? d + " " + el.dataset.days + " " : "") + p(h) + ":" + p(mi) + ":" + p(s);
      });
    };
    tick();
    setInterval(tick, 1000);
  }

  // ------------------------------------------------ card sliders: arrows, swipe (scroll) and a slow auto-advance
  $$("[data-slider]").forEach(function (box) {
    var track = $(".w-slides", box), timer;
    if (!track) return;
    var go = function (dir) {
      var w = track.clientWidth, end = track.scrollLeft + w >= track.scrollWidth - 4;
      track.scrollTo({ left: dir > 0 && end ? 0 : track.scrollLeft + dir * w, behavior: calm ? "auto" : "smooth" });
    };
    $$("[data-dir]", box).forEach(function (b) { b.addEventListener("click", function () { go(+b.dataset.dir); }); });
    var start = function () { if (!calm && !box.classList.contains("w-carousel")) timer = setInterval(function () { go(1); }, 6000); };
    var stop = function () { clearInterval(timer); };
    box.addEventListener("pointerenter", stop);
    box.addEventListener("pointerleave", start);
    box.addEventListener("focusin", stop);
    start();
  });

  // ------------------------------------------------ hero photo slider (fades, dots, title per photo)
  $$("[data-hero-slider]").forEach(function (hero) {
    var slides = $$(".w-hero-slide", hero), dots = $$("[data-go]", hero), i = 0, timer;
    var h1 = $("[data-hero-title]", hero), lead = $("[data-hero-text]", hero);
    var baseTitle = h1 ? h1.dataset.default || "" : "", baseText = lead ? lead.dataset.default || "" : "";
    var show = function (n) {
      i = (n + slides.length) % slides.length;
      slides.forEach(function (s, k) { s.classList.toggle("on", k === i); });
      dots.forEach(function (d, k) { d.classList.toggle("on", k === i); d.setAttribute("aria-selected", k === i); });
      if (h1) h1.textContent = slides[i].dataset.title || baseTitle;
      if (lead) lead.textContent = slides[i].dataset.text || baseText;
    };
    dots.forEach(function (d) { d.addEventListener("click", function () { show(+d.dataset.go); restart(); }); });
    var restart = function () { clearInterval(timer); if (!calm) timer = setInterval(function () { if (!document.hidden) show(i + 1); }, 6500); };
    hero.addEventListener("pointerenter", function () { clearInterval(timer); });
    hero.addEventListener("pointerleave", restart);
    restart();
  });

  // ------------------------------------------------ the featured offer pops up once per visitor
  var pop = $(".w-popup");
  if (pop && pop.showModal) {
    var key = "w_offer_seen_" + pop.dataset.offer, seen = true;
    try { seen = !!localStorage.getItem(key); } catch (e) { /* private mode: do not nag */ }
    if (!seen) {
      setTimeout(function () {
        if (document.querySelector("dialog[open]")) return;
        pop.showModal();
        try { localStorage.setItem(key, "1"); } catch (e) { /* ignore */ }
      }, 2500);
    }
    $(".w-popup-x", pop).addEventListener("click", function () { pop.close(); });
    pop.addEventListener("click", function (e) { if (e.target === pop) pop.close(); });
  }

  // ------------------------------------------------ photo lightbox
  var lb = $("[data-lightbox]");
  if (lb && lb.showModal) {
    var group = [], at = 0, img = $("img", lb), cap = $("figcaption", lb);
    var open = function (n) {
      at = (n + group.length) % group.length;
      img.src = group[at].href;
      img.alt = group[at].dataset.caption || "";
      cap.textContent = group[at].dataset.caption || "";
      $$("[data-lb-dir]", lb).forEach(function (b) { b.hidden = group.length < 2; });
      if (!lb.open) lb.showModal();
    };
    $$("[data-gallery]").forEach(function (g) {
      var links = $$("[data-lb]", g);
      links.forEach(function (a, n) {
        a.addEventListener("click", function (e) { e.preventDefault(); group = links; open(n); });
      });
    });
    $$("[data-lb-dir]", lb).forEach(function (b) { b.addEventListener("click", function () { open(at + +b.dataset.lbDir); }); });
    $("[data-lb-close]", lb).addEventListener("click", function () { lb.close(); });
    lb.addEventListener("click", function (e) { if (e.target === lb) lb.close(); });
    lb.addEventListener("keydown", function (e) {
      if (e.key === "ArrowRight") open(at + 1);
      if (e.key === "ArrowLeft") open(at - 1);
    });
  }

  // ------------------------------------------------ menu: search, category tabs, dish pop-up
  var search = $("[data-menu-search]");
  if (search) {
    var cats = $$("[data-cat]"), none = $("[data-no-match]");
    search.addEventListener("input", function () {
      var q = search.value.trim().toLowerCase(), any = false;
      cats.forEach(function (c) {
        var shown = 0;
        $$(".w-item", c).forEach(function (it) {
          var ok = !q || (it.dataset.name || "").indexOf(q) >= 0;
          (it.closest(".w-slide") || it).hidden = !ok;
          if (ok) shown += 1;
        });
        c.hidden = !shown || (q && c.classList.contains("w-popular"));
        if (shown && !c.hidden) any = true;
      });
      if (none) none.hidden = any;
    });
  }
  var tabs = $$("[data-tab]");
  if (tabs.length && "IntersectionObserver" in window) {
    var bar = $(".w-tabs");
    var mark = function (id) {
      tabs.forEach(function (t) {
        var on = t.dataset.tab === id;
        t.classList.toggle("on", on);
        if (on && bar) bar.scrollTo({ left: t.offsetLeft - bar.clientWidth / 2 + t.clientWidth / 2, behavior: calm ? "auto" : "smooth" });
      });
    };
    var spy = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) { if (e.isIntersecting) mark(e.target.id); });
    }, { rootMargin: "-35% 0px -60% 0px" });
    tabs.forEach(function (t) { var sec = document.getElementById(t.dataset.tab); if (sec) spy.observe(sec); });
  }
  var dish = $("[data-dish]");
  if (dish && dish.showModal) {
    var body = $(".w-dish-body", dish);
    var openDish = function (card) {
      body.innerHTML = "";
      var copy = card.cloneNode(true);
      copy.removeAttribute("tabindex");
      copy.classList.add("w-item-big");
      $$("img", copy).forEach(function (im) { im.loading = "eager"; im.sizes = "(max-width: 640px) 100vw, 560px"; });
      body.appendChild(copy);
      dish.showModal();
    };
    $$(".w-menu .w-item").forEach(function (card) {
      card.addEventListener("click", function () { openDish(card); });
      card.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openDish(card); } });
    });
    $("[data-dish-close]", dish).addEventListener("click", function () { dish.close(); });
    dish.addEventListener("click", function (e) { if (e.target === dish) dish.close(); });
  }
})();
