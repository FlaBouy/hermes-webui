// Help screen shared by the instrument panes (TOOLS > INSTRUMENTS), 2026-12-06.
// Every manual built for the instrument (static/biggy-instruments/build_manuals.py), a continuous page view,
// go-to-page, Cover, and Lookup across all manuals or the one shown. Styles: static/biggy-scope.css (.bsc-help*).

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

export class InstrumentHelp {
  // stage: element the screen covers; base: URL of the instrument's manuals folder; prefix: data-testid prefix;
  // back: label of the button that returns to the instrument; onClose: called after the screen is closed.
  constructor({ stage, base, prefix, back, onClose }) {
    this.stage = stage; this.base = base; this.prefix = prefix; this.back = back || 'Back'; this.onClose = onClose;
    this.help = null; this.manuals = null; this.man = null; this.page = null; this.jumping = false;
  }
  el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  isOpen() { return !!this.help && !this.help.root.hidden; }
  build() {
    const id = (s) => `${this.prefix}-${s}`;
    const root = this.el('div', 'bsc-help'); root.setAttribute('data-testid', id('manual'));
    const bar = this.el('div', 'bsc-help-bar'), pick = this.el('select', 'bsc-select bsc-help-pick');
    pick.setAttribute('aria-label', 'Manual'); pick.setAttribute('data-testid', id('help-manual'));
    pick.addEventListener('change', () => this.showManual(pick.value));
    const form = this.el('form', 'bsc-help-form'), input = this.el('input', 'bsc-help-in'); input.type = 'search'; input.placeholder = 'Lookup: keywords or a phrase';
    input.setAttribute('aria-label', 'Lookup'); input.setAttribute('data-testid', id('help-lookup'));
    const btn = (label, tid, fn) => { const b = this.el('button', 'biggy-fleet-desktop-close', label); b.type = 'button'; b.setAttribute('data-testid', id(tid)); if (fn) b.addEventListener('click', fn); return b; };
    const where = this.el('select', 'bsc-select bsc-help-where'); where.setAttribute('aria-label', 'Lookup in'); where.setAttribute('data-testid', id('help-where'));
    for (const [v, label] of [['all', 'All manuals'], ['this', 'This manual']]) { const o = this.el('option', '', label); o.value = v; where.append(o); }
    const go = btn('Lookup', 'help-go'); go.type = 'submit'; form.append(input, where, go);
    form.addEventListener('submit', (e) => { e.preventDefault(); this.lookup(input.value); });
    const goto = this.el('form', 'bsc-help-goto'), pageIn = this.el('input', 'bsc-help-in bsc-help-pagein'), total = this.el('span', 'bsc-help-count', '');
    pageIn.type = 'number'; pageIn.min = '1'; pageIn.setAttribute('aria-label', 'Go to page'); pageIn.setAttribute('data-testid', id('help-page'));
    goto.append(this.el('span', 'bsc-help-count', 'Page'), pageIn, total);
    goto.addEventListener('submit', (e) => { e.preventDefault(); this.showPage(Number(pageIn.value)); });
    pageIn.addEventListener('change', () => this.showPage(Number(pageIn.value)));
    bar.append(pick, form, btn('Cover', 'help-cover', () => this.showPage(1)), btn('◀', 'help-prev', () => this.showPage(this.page - 1)), goto, btn('▶', 'help-next', () => this.showPage(this.page + 1)), btn(this.back, 'help-close', () => this.close()));
    const body = this.el('div', 'bsc-help-body'), hits = this.el('ul', 'bsc-help-hits'), pageWrap = this.el('div', 'bsc-help-page');
    hits.setAttribute('data-testid', id('help-hits')); pageWrap.setAttribute('data-testid', id('help-pages')); pageWrap.tabIndex = 0; body.append(hits, pageWrap); root.append(bar, body);
    // The page view is one continuous scroll of every page of the manual shown; the page number follows the scroll.
    pageWrap.addEventListener('scroll', () => {
      const imgs = this.help.imgs; if (!imgs || this.jumping) return;
      const y = pageWrap.scrollTop + pageWrap.clientHeight * 0.35; let n = 1;
      for (let i = 0; i < imgs.length; i++) { if (imgs[i].offsetTop <= y) n = i + 1; else break; }
      if (n !== this.page) this.markPage(n);
    });
    this.stage.append(root); this.help = { root, pick, input, where, pageIn, total, hits, pageWrap, imgs: null };
  }
  async loadManuals() {                                        // the catalog and every manual's text (for Lookup)
    const get = async (url) => { const r = await fetch(url, { cache: 'no-cache' }); if (!r.ok) throw new Error(`Manuals are not available (${r.status})`); return r.json(); };
    const cat = await get(`${this.base}/manuals.json`);
    this.manuals = await Promise.all(cat.manuals.map(async (c) => {
      const m = await get(`${this.base}/${c.slug}/index.json`), flat = m.pages.map((t) => t.replace(/\s+/g, ' '));
      return { slug: c.slug, title: c.title, short: c.short, count: m.count, images: m.images, flat, low: flat.map((t) => t.toLowerCase()), page: 1 };
    }));
    if (!this.manuals.length) throw new Error('No manuals have been built for this instrument');
    this.help.pick.replaceChildren(...this.manuals.map((m) => { const o = this.el('option', '', `${m.short} (${m.count} p.)`); o.value = m.slug; o.title = m.title; return o; }));
  }
  layPages(m) {                                                // every page in order; images load as they come near the view
    const h = this.help, base = `${this.base}/${m.slug}`;
    return new Promise((resolve) => {
      const first = new Image();
      const lay = (w, ht) => {
        h.imgs = m.images.map((name, i) => { const img = this.el('img'); img.alt = `${m.short} page ${i + 1}`; img.width = w; img.height = ht; img.loading = i < 2 ? 'eager' : 'lazy'; img.decoding = 'async'; img.dataset.page = String(i + 1); img.src = `${base}/${name}`; return img; });
        h.pageWrap.replaceChildren(...h.imgs); h.pageWrap.scrollTop = 0; h.total.textContent = `/ ${m.count}`; h.pageIn.max = String(m.count); resolve();
      };
      first.onload = () => lay(first.naturalWidth, first.naturalHeight); first.onerror = () => lay(794, 1123);
      first.src = `${base}/${m.images[0]}`;
    });
  }
  async showManual(slug, page) {                               // open a manual (at its last page shown, or the one given)
    const m = (this.manuals || []).find((x) => x.slug === slug); if (!m) return;
    if (this.man !== m) { this.man = m; this.help.pick.value = m.slug; await this.layPages(m); }
    this.showPage(page == null ? m.page : page);
  }
  async open(query) {
    if (!this.help) this.build();
    const h = this.help; h.root.hidden = false;
    if (!this.manuals) {
      h.hits.replaceChildren(this.el('li', 'is-none', 'Loading the manuals…'));
      try { await this.loadManuals(); h.hits.replaceChildren(); await this.showManual(this.manuals[0].slug, 1); }
      catch (error) { this.manuals = null; h.hits.replaceChildren(this.el('li', 'is-none', String(error.message || 'Manuals are not available'))); return []; }
    }
    if (query) { h.input.value = query; return this.lookup(query); }
    h.input.focus(); return [];
  }
  close() { if (!this.help || this.help.root.hidden) return; this.help.root.hidden = true; this.onClose?.(); }
  markHits() { for (const li of this.help.hits.children) li.classList.toggle('is-sel', li.dataset.slug === this.man?.slug && Number(li.dataset.page) === this.page); }
  markPage(n) { const h = this.help; this.page = n; this.man.page = n; if (document.activeElement !== h.pageIn) h.pageIn.value = String(n); this.markHits(); }
  showPage(n) {                                                // jump: scroll the page view to page n of the manual shown
    const m = this.man, h = this.help; if (!m || !h.imgs) return;
    const p = clamp(Math.round(n) || 1, 1, m.count); this.page = p; m.page = p; h.pageIn.value = String(p); this.markHits();
    this.jumping = true; h.pageWrap.scrollTop = Math.max(0, h.imgs[p - 1].offsetTop - 8); requestAnimationFrame(() => { this.jumping = false; });
  }
  async lookup(text) {                                         // searches every manual (or the one shown); hits are listed per manual
    const h = this.help; if (!this.manuals) return [];
    const all = h.where.value === 'this' && this.man ? [this.man] : this.manuals;
    const phrase = String(text || '').trim().toLowerCase().replace(/\s+/g, ' '); h.hits.replaceChildren();
    if (!phrase) return [];
    const words = [...new Set(phrase.split(' ').filter((w) => w.length > 1))], times = (s, w) => { let c = 0, i = -1; while ((i = s.indexOf(w, i + 1)) >= 0) c += 1; return c; };
    // Rare words count for more than common ones ("holdoff" outweighs "trigger"); the hit text is taken around the rarest word found.
    const pagesTotal = all.reduce((a, m) => a + m.count, 0);
    const weight = words.map((w) => Math.log(pagesTotal / Math.max(1, all.reduce((a, m) => a + m.low.filter((low) => low.includes(w)).length, 0))) + 0.2);
    const rank = (needAll) => all.flatMap((m) => m.low.map((low, i) => {
      const pc = times(low, phrase), wc = words.map((w) => times(low, w)), every = wc.length > 0 && wc.every((c) => c > 0);
      if (!pc && (needAll ? !every : !wc.some((c) => c > 0))) return null;
      const rare = wc.reduce((best, c, k) => (c > 0 && (best < 0 || weight[k] > weight[best]) ? k : best), -1);
      const at = pc ? low.indexOf(phrase) : low.indexOf(words[rare]);
      return { manual: m.short, slug: m.slug, page: i + 1, score: pc * 8 + wc.reduce((a, c, k) => a + weight[k] * Math.min(c, 8), 0) + (every ? 3 : 0), snippet: m.flat[i].slice(Math.max(0, at - 50), at + 130).trim() };
    }).filter(Boolean)).sort((a, b) => b.score - a.score || a.page - b.page);
    let found = rank(true); if (!found.length) found = rank(false);
    if (!found.length) { h.hits.append(this.el('li', 'is-none', `Nothing in ${all.length > 1 ? 'the manuals' : this.man.short} for “${String(text).trim()}”`)); return []; }
    // Listed manual by manual in the order of the manual list (User Manual first), best pages first within each.
    const top = [];
    for (const m of all) {
      const mine = found.filter((r) => r.slug === m.slug); if (!mine.length) continue;
      h.hits.append(this.el('li', 'is-head', `${m.short} — ${mine.length} page${mine.length > 1 ? 's' : ''}`));
      for (const r of mine.slice(0, 30)) { top.push(r); h.hits.append(this.hitRow(r)); }
    }
    await this.showManual(top[0].slug, top[0].page);
    return top.map(({ manual, page, snippet }) => ({ manual, page, snippet }));
  }
  hitRow(r) {
    const li = this.el('li'); li.dataset.slug = r.slug; li.dataset.page = String(r.page); li.tabIndex = 0;
    li.append(this.el('b', '', `p. ${r.page}`), this.el('span', '', r.snippet));
    li.addEventListener('click', () => this.showManual(r.slug, r.page)); li.addEventListener('keydown', (e) => { if (e.key === 'Enter') this.showManual(r.slug, r.page); });
    return li;
  }
}
