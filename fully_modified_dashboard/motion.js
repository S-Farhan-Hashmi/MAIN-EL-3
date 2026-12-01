'use strict';

// Decorative motion only: no external resources, no tracking and no changes to model state.
(() => {
  const doc = document;
  const win = window;
  const reduced = win.matchMedia('(prefers-reduced-motion: reduce)');
  const finePointer = win.matchMedia('(hover: hover) and (pointer: fine)');
  const pattern = doc.getElementById('cursor-pattern');
  let frame = 0, active = false, x = 0, y = 0, targetX = 0, targetY = 0;

  const allowedPattern = () => !reduced.matches && finePointer.matches;
  const placePattern = () => {
    pattern.style.setProperty('--pointer-x', `${x.toFixed(2)}px`);
    pattern.style.setProperty('--pointer-y', `${y.toFixed(2)}px`);
  };
  const tick = () => {
    frame = 0;
    if (!active || !allowedPattern()) return;
    x += (targetX - x) * .19;
    y += (targetY - y) * .19;
    if (Math.abs(targetX - x) + Math.abs(targetY - y) < .45) {
      x = targetX;
      y = targetY;
      placePattern();
      return; // Stop the animation loop once the pointer reaches its new position.
    }
    placePattern();
    frame = win.requestAnimationFrame(tick);
  };
  const hidePattern = () => {
    active = false;
    if (frame) win.cancelAnimationFrame(frame);
    frame = 0;
    if (pattern) pattern.classList.remove('is-active');
  };

  if (pattern) {
    win.addEventListener('pointermove', event => {
      if (!allowedPattern() || event.pointerType === 'touch') return;
      targetX = event.clientX;
      targetY = event.clientY;
      if (!active) {
        active = true;
        x = targetX;
        y = targetY;
        placePattern();
        pattern.classList.add('is-active');
      }
      if (!frame) frame = win.requestAnimationFrame(tick);
    }, {passive: true});
    win.addEventListener('pointerout', event => { if (!event.relatedTarget) hidePattern(); }, {passive: true});
    win.addEventListener('blur', hidePattern);
    reduced.addEventListener?.('change', hidePattern);
    finePointer.addEventListener?.('change', hidePattern);
  }

  // Intercept only normal links between the home's file and the dashboard's file.
  // Section anchors, downloads, external links, Ctrl-click and middle click stay native.
  let pending = false;
  let timer = 0;
  const clearLeaving = () => {
    if (timer) win.clearTimeout(timer);
    timer = 0;
    pending = false;
    doc.body.classList.remove('is-leaving');
  };
  doc.addEventListener('click', event => {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || reduced.matches) return;
    const link = event.target.closest?.('a[href]');
    if (!link || (link.target && link.target !== '_self') || link.hasAttribute('download')) return;
    const from = new URL(win.location.href);
    const to = new URL(link.href, from);
    const known = ['index.html', 'dashboard.html','login.html','farmer.html','user.html'].map(name => new URL(name, from));
    const isSitePage = known.some(page => page.protocol === to.protocol && page.host === to.host && page.pathname === to.pathname);
    const sameDocument = from.protocol === to.protocol && from.host === to.host && from.pathname === to.pathname;
    if (!isSitePage || sameDocument) return;
    event.preventDefault();
    if (pending) return;
    pending = true;
    hidePattern();
    doc.body.classList.add('is-leaving');
    timer = win.setTimeout(() => win.location.assign(to.href), 170);
  });
  // Back/forward cache may restore a document after its departure animation.
  win.addEventListener('pageshow', clearLeaving);

  let sectionKey = null, sectionAnimation = null;
  win.waterMotion = {
    section(element, key) {
      const changed = sectionKey !== null && key !== sectionKey;
      sectionKey = key;
      if (sectionAnimation) sectionAnimation.cancel();
      sectionAnimation = null;
      if (!changed || reduced.matches || typeof element.animate !== 'function') return;
      sectionAnimation = element.animate(
        [{opacity: .45, transform: 'translateY(5px)'}, {opacity: 1, transform: 'translateY(0)'}],
        {duration: 210, easing: 'cubic-bezier(.2,.72,.3,1)'}
      );
    }
  };
})();
