/* Sterling AI Academy: installable web app helper (service worker + "Install app" buttons). */
(function () {
    'use strict';

    if ('serviceWorker' in navigator) {
        window.addEventListener('load', function () {
            navigator.serviceWorker.register('/sw.js', {scope: '/'}).catch(function () { /* the site works without it */ });
        });
    }

    var standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || window.navigator.standalone === true;
    var deferred = null;

    function each(selector, fn) { Array.prototype.forEach.call(document.querySelectorAll(selector), fn); }
    function setShown(selector, shown) { each(selector, function (el) { el.hidden = !shown; }); }

    if (standalone) { setShown('[data-pwa-item]', false); setShown('[data-pwa-ios]', false); return; }

    window.addEventListener('beforeinstallprompt', function (e) {
        e.preventDefault();
        deferred = e;
        setShown('[data-pwa-item]', true);
    });

    document.addEventListener('click', function (e) {
        var btn = e.target.closest ? e.target.closest('[data-pwa-install]') : null;
        if (!btn || !deferred) { return; }
        e.preventDefault();
        var prompt = deferred;
        deferred = null;
        prompt.prompt();
        var done = function () { setShown('[data-pwa-item]', false); };
        if (prompt.userChoice && prompt.userChoice.then) { prompt.userChoice.then(done, done); } else { done(); }
    });

    window.addEventListener('appinstalled', function () { setShown('[data-pwa-item]', false); });

    // iPhone / iPad Safari cannot show an install button: explain the manual steps instead.
    var ua = window.navigator.userAgent || '';
    var isIOS = /iphone|ipad|ipod/i.test(ua) || (/Macintosh/.test(ua) && 'ontouchend' in document);
    if (isIOS) { setShown('[data-pwa-ios]', true); }
})();
