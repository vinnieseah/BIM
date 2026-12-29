/**
 * BIM Unified Reusable Custom Dropdown Component
 * Version 2.14.9
 */
(function (global) {
  'use strict';

  const instances = new Map();

  function closeAllDropdowns(exceptInstance) {
    instances.forEach((inst) => {
      if (inst !== exceptInstance && inst.isOpen) {
        inst.close();
      }
    });
  }

  // Global click-outside listener
  document.addEventListener('click', (e) => {
    let clickedInside = false;
    instances.forEach((inst) => {
      if ((inst.container && inst.container.contains(e.target)) || (inst.panel && inst.panel.contains(e.target))) {
        clickedInside = true;
      }
    });
    if (!clickedInside) {
      closeAllDropdowns();
    }
  });

  // Global Escape key listener
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      closeAllDropdowns();
    }
  });

  class BimSelect {
    constructor(selectEl, config = {}) {
      this.selectEl = selectEl;
      this.config = Object.assign({
        searchable: false,
        variant: 'default', // 'default', 'compact-pill', 'queue', 'rows-per-page', 'row-industry'
        placeholder: 'Select...',
        searchPlaceholder: 'Search...',
        portal: true // mount panel to document.body when opened to prevent clipping
      }, config);

      if (instances.has(this.selectEl)) {
        const oldInst = instances.get(this.selectEl);
        if (oldInst && oldInst !== this) {
          oldInst.destroy();
        }
      }

      this.isOpen = false;
      this.highlightedIndex = -1;
      this.optionsData = [];
      this.filteredIndices = [];
      this._scrollHandler = null;

      this.initDOM();
      this.bindEvents();
      this.syncFromNative();
      this.initObserver();

      instances.set(this.selectEl, this);
    }

    initDOM() {
      // Remove any existing container if already initialized
      if (this.selectEl.parentNode) {
        const existingContainer = this.selectEl.id 
          ? this.selectEl.parentNode.querySelector(`.bim-select-container[data-for="${this.selectEl.id}"]`)
          : this.selectEl.parentNode.querySelector(`.bim-select-container`);
        if (existingContainer && existingContainer.parentNode) {
          existingContainer.remove();
        }
      }

      this.selectEl.classList.add('bim-select-native-hidden');

      // Container
      this.container = document.createElement('div');
      this.container.className = `bim-select-container bim-select-${this.config.variant}`;
      if (this.config.searchable) this.container.classList.add('is-searchable');
      if (this.selectEl.id) this.container.dataset.for = this.selectEl.id;

      // Trigger button
      this.trigger = document.createElement('button');
      this.trigger.type = 'button';
      this.trigger.className = 'bim-select-trigger';
      this.trigger.setAttribute('aria-haspopup', 'listbox');
      this.trigger.setAttribute('aria-expanded', 'false');

      this.labelSpan = document.createElement('span');
      this.labelSpan.className = 'bim-select-label';
      this.labelSpan.textContent = this.config.placeholder;

      this.arrowSpan = document.createElement('span');
      this.arrowSpan.className = 'bim-select-arrow';
      this.arrowSpan.innerHTML = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"></polyline></svg>`;

      this.trigger.appendChild(this.labelSpan);
      this.trigger.appendChild(this.arrowSpan);
      this.container.appendChild(this.trigger);

      // Panel
      this.panel = document.createElement('div');
      this.panel.className = `bim-select-panel bim-panel-${this.config.variant}`;
      this.panel.setAttribute('role', 'listbox');
      this.panel.style.display = 'none';

      // Search Box if searchable
      if (this.config.searchable) {
        this.searchBox = document.createElement('div');
        this.searchBox.className = 'bim-select-search-box';
        this.searchBox.innerHTML = `
          <svg class="bim-select-search-icon" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
            <circle cx="11" cy="11" r="8"></circle>
            <line x1="21" y1="21" x2="16.65" y2="16.65"></line>
          </svg>
        `;
        this.searchInput = document.createElement('input');
        this.searchInput.type = 'text';
        this.searchInput.className = 'bim-select-search-input';
        this.searchInput.placeholder = this.config.searchPlaceholder;
        this.searchInput.autocomplete = 'off';
        this.searchBox.appendChild(this.searchInput);
        this.panel.appendChild(this.searchBox);
      }

      // Options list
      this.optionsList = document.createElement('div');
      this.optionsList.className = 'bim-select-options';
      this.panel.appendChild(this.optionsList);

      // Empty message
      this.emptyMsg = document.createElement('div');
      this.emptyMsg.className = 'bim-select-empty';
      this.emptyMsg.textContent = 'No matching options';
      this.emptyMsg.style.display = 'none';
      this.panel.appendChild(this.emptyMsg);

      this.container.appendChild(this.panel);

      // Insert container after native select
      if (this.selectEl.parentNode) {
        this.selectEl.parentNode.insertBefore(this.container, this.selectEl.nextSibling);
      }
    }

    bindEvents() {
      // Toggle panel on trigger click
      this.trigger.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        this.toggle();
      });

      // Keyboard navigation on trigger
      this.trigger.addEventListener('keydown', (e) => {
        if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          if (!this.isOpen) {
            this.open();
          } else {
            this.highlightNext();
          }
        } else if (e.key === 'ArrowUp' && this.isOpen) {
          e.preventDefault();
          this.highlightPrev();
        } else if (e.key === 'Escape' && this.isOpen) {
          e.preventDefault();
          this.close();
        }
      });

      // Search input events
      if (this.searchInput) {
        this.searchInput.addEventListener('input', (e) => {
          this.filterOptions(e.target.value);
        });

        this.searchInput.addEventListener('keydown', (e) => {
          if (e.key === 'ArrowDown') {
            e.preventDefault();
            this.highlightNext();
          } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            this.highlightPrev();
          } else if (e.key === 'Enter') {
            e.preventDefault();
            this.selectHighlighted();
          } else if (e.key === 'Escape') {
            e.preventDefault();
            this.close();
          }
        });
      }

      // Listen for changes on native select
      this.selectEl.addEventListener('change', () => {
        this.syncSelectedFromNative();
      });
    }

    initObserver() {
      this.observer = new MutationObserver(() => {
        this.syncFromNative();
      });
      this.observer.observe(this.selectEl, { childList: true, subtree: true, attributes: true });
    }

    syncFromNative() {
      const options = Array.from(this.selectEl.options);
      this.optionsData = options.map((opt, idx) => ({
        value: opt.value,
        text: opt.textContent || opt.value,
        disabled: opt.disabled,
        selected: opt.selected,
        index: idx
      }));

      this.renderOptionsList();
      this.syncSelectedFromNative();
    }

    syncSelectedFromNative() {
      const selectedOpt = this.selectEl.options[this.selectEl.selectedIndex];
      if (selectedOpt) {
        this.labelSpan.textContent = selectedOpt.textContent || selectedOpt.value || this.config.placeholder;
        this.labelSpan.title = selectedOpt.textContent || selectedOpt.value;
      } else {
        this.labelSpan.textContent = this.config.placeholder;
        this.labelSpan.title = '';
      }

      const val = this.selectEl.value;
      const optionEls = this.optionsList.querySelectorAll('.bim-select-option');
      optionEls.forEach((el) => {
        const isMatch = el.dataset.value === val;
        el.classList.toggle('is-selected', isMatch);
        el.setAttribute('aria-selected', isMatch ? 'true' : 'false');
      });
    }

    renderOptionsList() {
      this.optionsList.innerHTML = '';
      this.filteredIndices = [];

      this.optionsData.forEach((opt, idx) => {
        const row = document.createElement('div');
        row.className = 'bim-select-option';
        row.dataset.value = opt.value;
        row.dataset.index = idx;
        row.setAttribute('role', 'option');
        row.setAttribute('aria-selected', opt.selected ? 'true' : 'false');
        if (opt.selected) row.classList.add('is-selected');
        if (opt.disabled) row.classList.add('is-disabled');

        const textSpan = document.createElement('span');
        textSpan.className = 'bim-select-option-text';
        textSpan.textContent = opt.text;
        textSpan.title = opt.text;

        const checkIcon = document.createElement('span');
        checkIcon.className = 'bim-select-check';
        checkIcon.innerHTML = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg>`;

        row.appendChild(textSpan);
        row.appendChild(checkIcon);

        row.addEventListener('click', (e) => {
          e.preventDefault();
          e.stopPropagation();
          if (!opt.disabled) {
            this.selectValue(opt.value);
          }
        });

        row.addEventListener('mouseenter', () => {
          this.setHighlight(idx);
        });

        this.optionsList.appendChild(row);
        this.filteredIndices.push(idx);
      });
    }

    filterOptions(query) {
      const q = (query || '').toLowerCase().trim();
      let matchCount = 0;
      this.filteredIndices = [];

      const optionEls = this.optionsList.querySelectorAll('.bim-select-option');
      this.optionsData.forEach((opt, idx) => {
        const el = optionEls[idx];
        if (!el) return;
        const matches = !q || opt.text.toLowerCase().includes(q) || opt.value.toLowerCase().includes(q);
        if (matches) {
          el.style.display = 'flex';
          this.filteredIndices.push(idx);
          matchCount++;
        } else {
          el.style.display = 'none';
        }
      });

      if (this.emptyMsg) {
        this.emptyMsg.style.display = matchCount === 0 ? 'block' : 'none';
      }

      if (this.filteredIndices.length > 0) {
        this.setHighlight(this.filteredIndices[0]);
      } else {
        this.setHighlight(-1);
      }
    }

    setHighlight(idx) {
      this.highlightedIndex = idx;
      const optionEls = this.optionsList.querySelectorAll('.bim-select-option');
      optionEls.forEach((el, i) => {
        const isHl = i === idx;
        el.classList.toggle('is-highlighted', isHl);
        if (isHl) {
          el.scrollIntoView({ block: 'nearest' });
        }
      });
    }

    highlightNext() {
      if (this.filteredIndices.length === 0) return;
      const curPos = this.filteredIndices.indexOf(this.highlightedIndex);
      const nextPos = curPos < this.filteredIndices.length - 1 ? curPos + 1 : 0;
      this.setHighlight(this.filteredIndices[nextPos]);
    }

    highlightPrev() {
      if (this.filteredIndices.length === 0) return;
      const curPos = this.filteredIndices.indexOf(this.highlightedIndex);
      const prevPos = curPos > 0 ? curPos - 1 : this.filteredIndices.length - 1;
      this.setHighlight(this.filteredIndices[prevPos]);
    }

    selectHighlighted() {
      if (this.highlightedIndex >= 0 && this.highlightedIndex < this.optionsData.length) {
        const opt = this.optionsData[this.highlightedIndex];
        if (opt && !opt.disabled) {
          this.selectValue(opt.value);
        }
      }
    }

    selectValue(val) {
      if (this.selectEl.value !== val) {
        this.selectEl.value = val;
        this.selectEl.dispatchEvent(new Event('change', { bubbles: true }));
      }
      this.syncSelectedFromNative();
      this.close();
      this.trigger.focus();
    }

    open() {
      if (this.isOpen) return;
      closeAllDropdowns(this);

      this.isOpen = true;
      this.container.classList.add('is-open');
      this.trigger.setAttribute('aria-expanded', 'true');

      if (this.config.portal) {
        if (this.panel.parentNode !== document.body) {
          document.body.appendChild(this.panel);
        }
      }

      this.panel.style.display = 'flex';

      if (this.searchInput) {
        this.searchInput.value = '';
        this.filterOptions('');
        setTimeout(() => this.searchInput.focus(), 25);
      }

      this.adjustPosition();

      const selIdx = this.optionsData.findIndex(o => o.value === this.selectEl.value);
      if (selIdx >= 0) {
        this.setHighlight(selIdx);
      }

      this._scrollHandler = () => {
        if (this.isOpen) {
          this.adjustPosition();
        }
      };
      window.addEventListener('scroll', this._scrollHandler, true);
      window.addEventListener('resize', this._scrollHandler);
    }

    adjustPosition() {
      this.panel.classList.remove('align-right', 'open-upwards');
      const rect = this.trigger.getBoundingClientRect();
      const panelWidth = Math.max(rect.width, 220);
      const viewportWidth = window.innerWidth;
      const viewportHeight = window.innerHeight;

      const spaceBelow = viewportHeight - rect.bottom;
      const spaceAbove = rect.top;
      const openUpwards = spaceBelow < 250 && spaceAbove > spaceBelow;
      const alignRight = rect.left + panelWidth > viewportWidth - 16;

      if (openUpwards) {
        this.panel.classList.add('open-upwards');
      }
      if (alignRight) {
        this.panel.classList.add('align-right');
      }

      if (this.config.portal && this.panel.parentNode === document.body) {
        this.panel.style.position = 'fixed';
        this.panel.style.zIndex = '999999';
        this.panel.style.minWidth = Math.max(rect.width, 200) + 'px';
        this.panel.style.maxWidth = Math.min(360, viewportWidth - 32) + 'px';

        if (openUpwards) {
          this.panel.style.top = 'auto';
          this.panel.style.bottom = (viewportHeight - rect.top + 4) + 'px';
        } else {
          this.panel.style.top = (rect.bottom + 4) + 'px';
          this.panel.style.bottom = 'auto';
        }

        if (alignRight) {
          this.panel.style.left = 'auto';
          this.panel.style.right = (viewportWidth - rect.right) + 'px';
        } else {
          this.panel.style.left = rect.left + 'px';
          this.panel.style.right = 'auto';
        }
      }
    }

    close() {
      if (!this.isOpen) return;
      this.isOpen = false;
      this.container.classList.remove('is-open');
      this.trigger.setAttribute('aria-expanded', 'false');
      this.panel.style.display = 'none';
      this.setHighlight(-1);

      if (this._scrollHandler) {
        window.removeEventListener('scroll', this._scrollHandler, true);
        window.removeEventListener('resize', this._scrollHandler);
        this._scrollHandler = null;
      }
    }

    toggle() {
      if (this.isOpen) {
        this.close();
      } else {
        this.open();
      }
    }

    destroy() {
      if (this.observer) this.observer.disconnect();
      if (this._scrollHandler) {
        window.removeEventListener('scroll', this._scrollHandler, true);
        window.removeEventListener('resize', this._scrollHandler);
        this._scrollHandler = null;
      }
      if (this.panel && this.panel.parentNode) {
        this.panel.parentNode.removeChild(this.panel);
      }
      if (this.container && this.container.parentNode) {
        this.container.parentNode.removeChild(this.container);
      }
      this.selectEl.classList.remove('bim-select-native-hidden');
      instances.delete(this.selectEl);
    }
  }

  global.BimDropdown = {
    init: function (selectOrId, options = {}) {
      const el = typeof selectOrId === 'string' ? document.getElementById(selectOrId) : selectOrId;
      if (!el) return null;
      if (instances.has(el)) {
        instances.get(el).syncFromNative();
        return instances.get(el);
      }
      return new BimSelect(el, options);
    },
    sync: function (selectOrId) {
      const el = typeof selectOrId === 'string' ? document.getElementById(selectOrId) : selectOrId;
      if (!el) return;
      const inst = instances.get(el);
      if (inst) {
        inst.syncFromNative();
      }
    },
    setValue: function (selectOrId, value) {
      const el = typeof selectOrId === 'string' ? document.getElementById(selectOrId) : selectOrId;
      if (!el) return;
      el.value = value;
      const inst = instances.get(el);
      if (inst) {
        inst.syncSelectedFromNative();
      }
    },
    closeAll: closeAllDropdowns,
    getInstance: function (selectOrId) {
      const el = typeof selectOrId === 'string' ? document.getElementById(selectOrId) : selectOrId;
      return instances.get(el) || null;
    }
  };

  // Apple-styled unified enhancement for standard select elements (used across index & pipeline monitor)
  class AppleDropdownInstance {
    constructor(selectEl, options = {}) {
      this.select = selectEl;
      this.options = options;
      this.isOpen = false;
      this.highlightedIndex = -1;
      this.filterTerm = '';
      this.init();
    }

    init() {
      if (this.select.dataset.appleEnhanced === 'true') return;
      this.select.dataset.appleEnhanced = 'true';

      this.container = document.createElement('div');
      this.container.className = 'apple-dropdown-container';
      if (this.select.id) this.container.dataset.for = this.select.id;
      if (this.select.className) {
        this.container.classList.add(...this.select.className.split(' ').filter(c => c && c !== 'platform' && c !== 'filter-select' && c !== 'dict-select'));
      }
      if (this.select.closest('.darkpanel')) this.container.classList.add('darkpanel');

      this.trigger = document.createElement('button');
      this.trigger.type = 'button';
      this.trigger.className = 'apple-dropdown-trigger';
      this.trigger.setAttribute('aria-haspopup', 'listbox');
      this.trigger.setAttribute('aria-expanded', 'false');

      this.label = document.createElement('span');
      this.label.className = 'apple-dropdown-label';

      this.chevron = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      this.chevron.setAttribute('class', 'apple-dropdown-chevron');
      this.chevron.setAttribute('viewBox', '0 0 24 24');
      this.chevron.setAttribute('fill', 'none');
      this.chevron.setAttribute('stroke', 'currentColor');
      this.chevron.setAttribute('stroke-width', '2.5');
      this.chevron.setAttribute('stroke-linecap', 'round');
      this.chevron.setAttribute('stroke-linejoin', 'round');
      const polyline = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
      polyline.setAttribute('points', '6 9 12 15 18 9');
      this.chevron.appendChild(polyline);

      this.trigger.appendChild(this.label);
      this.trigger.appendChild(this.chevron);

      this.menu = document.createElement('div');
      this.menu.className = 'apple-dropdown-menu';
      this.menu.setAttribute('role', 'listbox');

      this.container.appendChild(this.trigger);
      this.container.appendChild(this.menu);

      this.select.parentNode.insertBefore(this.container, this.select);
      this.select.style.display = 'none';

      this.sync();
      this.bindEvents();

      this.observer = new MutationObserver(() => this.sync());
      this.observer.observe(this.select, { childList: true, subtree: true, attributes: true, attributeFilter: ['selected', 'value', 'disabled'] });
    }

    sync() {
      const selectedOpt = this.select.options[this.select.selectedIndex] || this.select.options[0];
      this.label.textContent = selectedOpt ? selectedOpt.text : 'Select...';
      this.renderItems();
    }

    renderItems() {
      this.menu.innerHTML = '';
      const opts = Array.from(this.select.options);

      if (opts.length > 6) {
        const searchBox = document.createElement('div');
        searchBox.className = 'apple-dropdown-search-box';
        const searchInput = document.createElement('input');
        searchInput.type = 'search';
        searchInput.className = 'apple-dropdown-search-input';
        searchInput.placeholder = 'Search options...';
        searchInput.value = this.filterTerm;

        searchInput.addEventListener('input', (e) => {
          this.filterTerm = e.target.value.toLowerCase().trim();
          this.filterItems();
        });

        searchInput.addEventListener('keydown', (e) => {
          if (e.key === 'ArrowDown') {
            e.preventDefault();
            this.highlightNext();
          } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            this.highlightPrev();
          } else if (e.key === 'Enter') {
            e.preventDefault();
            this.selectHighlighted();
          } else if (e.key === 'Escape') {
            e.preventDefault();
            this.close();
          }
        });

        searchBox.appendChild(searchInput);
        this.menu.appendChild(searchBox);
        this.searchInput = searchInput;
      } else {
        this.searchInput = null;
      }

      this.itemsList = document.createElement('div');
      this.itemsList.className = 'apple-dropdown-list';

      opts.forEach((opt, idx) => {
        const item = document.createElement('div');
        item.className = 'apple-dropdown-item';
        item.dataset.value = opt.value;
        item.dataset.index = idx;
        item.textContent = opt.text;

        if (opt.selected) item.classList.add('selected');
        if (opt.disabled) {
          item.classList.add('disabled');
          item.style.opacity = '0.4';
          item.style.pointerEvents = 'none';
        }

        item.addEventListener('click', (e) => {
          e.stopPropagation();
          this.selectOption(opt.value);
        });

        this.itemsList.appendChild(item);
      });

      this.menu.appendChild(this.itemsList);
      this.filterItems();
    }

    filterItems() {
      if (!this.itemsList) return;
      const items = Array.from(this.itemsList.querySelectorAll('.apple-dropdown-item'));
      let visibleCount = 0;

      items.forEach(item => {
        const matches = !this.filterTerm || item.textContent.toLowerCase().includes(this.filterTerm);
        item.style.display = matches ? 'flex' : 'none';
        if (matches) visibleCount++;
      });

      let emptyMsg = this.menu.querySelector('.apple-dropdown-empty');
      if (visibleCount === 0) {
        if (!emptyMsg) {
          emptyMsg = document.createElement('div');
          emptyMsg.className = 'apple-dropdown-empty';
          emptyMsg.textContent = 'No matching options';
          this.itemsList.appendChild(emptyMsg);
        }
      } else if (emptyMsg) {
        emptyMsg.remove();
      }
    }

    bindEvents() {
      this.trigger.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        this.toggle();
      });

      this.trigger.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ' || e.key === 'ArrowDown') {
          e.preventDefault();
          this.open();
        } else if (e.key === 'Escape') {
          this.close();
        }
      });

      document.addEventListener('click', (e) => {
        if (!this.container.contains(e.target)) {
          this.close();
        }
      });
    }

    toggle() {
      if (this.isOpen) this.close();
      else this.open();
    }

    open() {
      document.querySelectorAll('.apple-dropdown-container.open').forEach(c => {
        if (c !== this.container) c.classList.remove('open');
      });

      this.isOpen = true;
      this.container.classList.add('open');
      this.trigger.setAttribute('aria-expanded', 'true');

      const rect = this.container.getBoundingClientRect();
      const menuWidth = Math.max(rect.width, 220);
      if (rect.left + menuWidth > window.innerWidth - 16) {
        this.container.classList.add('align-right');
      } else {
        this.container.classList.remove('align-right');
      }

      if (this.searchInput) {
        setTimeout(() => this.searchInput.focus(), 50);
      }
    }

    close() {
      if (!this.isOpen) return;
      this.isOpen = false;
      this.container.classList.remove('open');
      this.trigger.setAttribute('aria-expanded', 'false');
      this.filterTerm = '';
      if (this.searchInput) {
        this.searchInput.value = '';
        this.filterItems();
      }
    }

    selectOption(val) {
      if (this.select.value !== val) {
        this.select.value = val;
        this.select.dispatchEvent(new Event('change', { bubbles: true }));
        this.select.dispatchEvent(new Event('input', { bubbles: true }));
      }
      this.sync();
      this.close();
      this.trigger.focus();
    }

    highlightNext() {
      const visible = Array.from(this.itemsList.querySelectorAll('.apple-dropdown-item')).filter(it => it.style.display !== 'none');
      if (!visible.length) return;
      this.highlightedIndex = (this.highlightedIndex + 1) % visible.length;
      visible.forEach((it, i) => it.classList.toggle('highlighted', i === this.highlightedIndex));
      visible[this.highlightedIndex].scrollIntoView({ block: 'nearest' });
    }

    highlightPrev() {
      const visible = Array.from(this.itemsList.querySelectorAll('.apple-dropdown-item')).filter(it => it.style.display !== 'none');
      if (!visible.length) return;
      this.highlightedIndex = (this.highlightedIndex - 1 + visible.length) % visible.length;
      visible.forEach((it, i) => it.classList.toggle('highlighted', i === this.highlightedIndex));
      visible[this.highlightedIndex].scrollIntoView({ block: 'nearest' });
    }

    selectHighlighted() {
      const visible = Array.from(this.itemsList.querySelectorAll('.apple-dropdown-item')).filter(it => it.style.display !== 'none');
      if (visible[this.highlightedIndex]) {
        this.selectOption(visible[this.highlightedIndex].dataset.value);
      }
    }
  }

  function initApple(selectEl, opts) {
    if (!selectEl) return null;
    return new AppleDropdownInstance(selectEl, opts);
  }

  function initAllApple(rootEl = document) {
    const selects = rootEl.querySelectorAll('select:not([data-apple-enhanced="true"]):not([data-bim-enhanced="true"])');
    const instancesList = [];
    selects.forEach(s => {
      if (!s.closest('.native-select-only')) {
        instancesList.push(initApple(s));
      }
    });
    return instancesList;
  }

  global.AppleDropdown = {
    init: initApple,
    initAll: initAllApple,
    closeAll: closeAllDropdowns
  };

  // Auto-init on DOMContentLoaded for unenhanced dropdowns
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => initAllApple());
    } else {
      setTimeout(() => initAllApple(), 0);
    }
  }

})(window);
