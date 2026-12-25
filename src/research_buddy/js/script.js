/* ─────────────────────────────────────────────────────────────────────────
   AI Trading System — Master Reference  |  build.py generated
   All behaviour inside DOMContentLoaded. No inline onclick attributes.
───────────────────────────────────────────────────────────────────────── */

document.addEventListener('DOMContentLoaded', function() {

const TABS = /*TABS_INJECT*/[]/*END_INJECT*/;

/* ── helpers ── */
function $(id) { return document.getElementById(id); }

/* ── Tab bar fade-edge indicators ────────────────────────────────────── */
var _tabScroll = $('tab-scroll');
var _tabScrollWrap = $('tab-scroll-wrap');

function _updateTabFade() {
  if (!_tabScroll || !_tabScrollWrap) return;
  var atLeft  = _tabScroll.scrollLeft <= 1;
  var atRight = _tabScroll.scrollLeft + _tabScroll.clientWidth >= _tabScroll.scrollWidth - 1;
  _tabScrollWrap.classList.toggle('fade-left',  !atLeft);
  _tabScrollWrap.classList.toggle('fade-right', !atRight);
}

function _scrollTabIntoView(tab) {
  if (TABS.indexOf(tab) === -1) return;
  var btn = document.querySelector('.tab-btn[data-tab="' + tab + '"]');
  if (!btn || !_tabScroll) return;
  var tsRect  = _tabScroll.getBoundingClientRect();
  var btnRect = btn.getBoundingClientRect();
  if (btnRect.left < tsRect.left) {
    _tabScroll.scrollLeft += btnRect.left - tsRect.left - 8;
  } else if (btnRect.right > tsRect.right) {
    _tabScroll.scrollLeft += btnRect.right - tsRect.right + 8;
  }
}

if (_tabScroll) {
  _tabScroll.addEventListener('scroll', _updateTabFade, { passive: true });
  window.addEventListener('resize', _updateTabFade, { passive: true });
  _updateTabFade();
}

/* ── Tab switching ────────────────────────────────────────────────────── */
function switchTab(tab, noSave) {
  TABS.forEach(function(t) {
    var content = $('tab-' + t);
    if (content) content.classList.toggle('active', t === tab);
    var btn = document.querySelector('.tab-btn[data-tab="' + t + '"]');
    if (btn) btn.classList.toggle('active', t === tab);
    var nav = document.querySelector('.tab-nav[data-for="' + t + '"]');
    if (nav) nav.classList.toggle('active', t === tab);
  });
  var sb = $('sidebar');
  if (sb && window.matchMedia('(max-width: 768px), (max-height: 500px)').matches) sb.classList.remove('open');
  if (!noSave) try { sessionStorage.setItem('activeTab', tab); } catch(e) {}
  _scrollTabIntoView(tab);
  updateSpy();
}

/* Tab bar clicks — event delegation on #tab-bar */
var tabBar = $('tab-bar');
if (tabBar) {
  tabBar.addEventListener('click', function(e) {
    var btn = e.target.closest('.tab-btn[data-tab]');
    if (btn) {
      switchTab(btn.getAttribute('data-tab'));
      $('main').scrollTo(0, 0);
      // The old #hash no longer says where the reader is; a reload would jump back to it.
      if (location.hash) try { history.replaceState(null, '', location.pathname + location.search); } catch(e) {}
    }
  });
}

/* ── Sidebar toggle (mobile) ─────────────────────────────────────────── */
var menuToggle = $('menu-toggle');
if (menuToggle) {
  menuToggle.addEventListener('click', function(e) {
    e.stopPropagation();
    var sb = $('sidebar');
    if (sb) sb.classList.toggle('open');
  });
}

/* ── Theme toggle ───────────────────────────────────────────────────── */
function applyThemeIcon() {
  var btn = $('theme-toggle');
  if (!btn) return;
  var dark = document.documentElement.getAttribute('data-theme') === 'dark';
  btn.textContent = dark ? '☀' : '☾';
}

var themeToggle = $('theme-toggle');
if (themeToggle) {
  applyThemeIcon();
  themeToggle.addEventListener('click', function() {
    var html = document.documentElement;
    var dark = html.getAttribute('data-theme') === 'dark';
    if (dark) html.removeAttribute('data-theme');
    else      html.setAttribute('data-theme', 'dark');
    try { localStorage.setItem('rb-theme', dark ? 'light' : 'dark'); } catch(e) {}
    applyThemeIcon();
  });
}

/* Close sidebar when clicking outside on mobile */
document.addEventListener('click', function(e) {
  var sb = $('sidebar');
  if (sb && sb.classList.contains('open')) {
    if (!sb.contains(e.target) && e.target !== $('menu-toggle')) {
      sb.classList.remove('open');
    }
  }
});

/* Restore saved tab on load */
try {
  var saved = sessionStorage.getItem('activeTab');
  if (saved && TABS.indexOf(saved) >= 0) switchTab(saved, true);
} catch(e) {}

/* ── In-page links: open the tab that holds the target ───────────────── */
function revealHash(hash) {
  var id = hash.slice(1);
  try { id = decodeURIComponent(id); } catch(e) {}
  var el = id && $(id);
  var content = el && el.closest('.tab-content');
  if (!content) return;
  if (!content.classList.contains('active')) switchTab(content.id.slice('tab-'.length));
  el.scrollIntoView();
}

/* On click as well as on hashchange: following the current #hash again fires no hashchange. */
document.addEventListener('click', function(e) {
  if (e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
  var link = e.target.closest('a[href^="#"]');
  if (link) revealHash(link.getAttribute('href'));
});
window.addEventListener('hashchange', function() { revealHash(location.hash); });

/* ── Active nav highlighting on scroll ───────────────────────────────── */
var _mainArea = $('main');

function updateSpy() {
  if (!_mainArea) return;
  var activeNav = document.querySelector('.tab-nav.active');
  if (!activeNav) return;

  // The nav lists the tab's headings in document order: highlight the last one
  // scrolled past a line 100px below the top of the viewport area.
  var navLinks = Array.from(activeNav.querySelectorAll('a[href^="#"]'));
  var best = null;
  var mainTop = _mainArea.getBoundingClientRect().top;
  for (var i = 0; i < navLinks.length; i++) {
    var el = $(navLinks[i].getAttribute('href').slice(1));
    if (!el) continue;
    if (el.getBoundingClientRect().top - mainTop > 100) break;
    best = navLinks[i];
  }
  if (best) navLinks.forEach(function(l) { l.classList.toggle('active', l === best); });
}

if (_mainArea) {
  _mainArea.addEventListener('scroll', updateSpy, { passive: true });
}

if (typeof hljs !== 'undefined') hljs.highlightAll();

/* Last, once the layout is final */
revealHash(location.hash);
updateSpy();

});
