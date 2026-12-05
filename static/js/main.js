/* সংবাদবেলা — front-end behaviour */
(function () {
  'use strict';

  // Back-to-top button
  var toTop = document.getElementById('toTop');
  if (toTop) {
    window.addEventListener('scroll', function () {
      if (window.scrollY > 400) toTop.classList.add('show');
      else toTop.classList.remove('show');
    }, { passive: true });
    toTop.addEventListener('click', function () {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    });
  }

  // Mobile nav toggle for sub-items
  var nav = document.getElementById('mainnav');
  if (nav) {
    nav.querySelectorAll('a').forEach(function (a) {
      a.addEventListener('click', function () { nav.classList.remove('open'); });
    });
  }

  // Lazy-load images via IntersectionObserver when not natively supported
  var imgs = document.querySelectorAll('img[loading="lazy"]');
  if ('loading' in HTMLImageElement.prototype === false && 'IntersectionObserver' in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) {
          var im = en.target;
          if (im.dataset.src) { im.src = im.dataset.src; delete im.dataset.src; }
          io.unobserve(im);
        }
      });
    }, { rootMargin: '200px' });
    imgs.forEach(function (im) { io.observe(im); });
  }

  // Article share buttons (copy link)
  document.querySelectorAll('[data-share]').forEach(function (btn) {
    btn.addEventListener('click', function (e) {
      e.preventDefault();
      var type = btn.getAttribute('data-share');
      var url = encodeURIComponent(window.location.href);
      var title = encodeURIComponent(document.title);
      var target;
      if (type === 'fb')      target = 'https://www.facebook.com/sharer/sharer.php?u=' + url;
      else if (type === 'tw') target = 'https://twitter.com/intent/tweet?url=' + url + '&text=' + title;
      else if (type === 'wa') target = 'https://wa.me/?text=' + title + '%20' + url;
      else if (type === 'lk') target = 'https://www.linkedin.com/sharing/share-offsite/?url=' + url;
      else if (type === 'cp') {
        navigator.clipboard.writeText(window.location.href).then(function () {
          var orig = btn.innerHTML;
          btn.innerHTML = '✓';
          setTimeout(function () { btn.innerHTML = orig; }, 1500);
        });
        return;
      }
      window.open(target, '_blank', 'noopener,width=600,height=500');
    });
  });
})();
