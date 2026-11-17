/* Minimal DOM used by the browser-code smoke test: enough of the browser API for
   core.js and the view modules to render into it. It is deliberately tiny — it is
   not a DOM implementation, just a way to execute the UI code outside a browser. */

class TextNode {
  constructor(text) { this.nodeType = 3; this._text = String(text); this.parentNode = null; this.children = []; }
  get textContent() { return this._text; }
  set textContent(value) { this._text = String(value); }
  get firstChild() { return null; }
  get lastChild() { return null; }
}

class Element {
  constructor(tag, doc) {
    this.nodeType = 1;
    this.tagName = String(tag).toUpperCase();
    this.children = [];
    this.attributes = {};
    this.style = {};
    this.className = '';
    this.listeners = {};
    this.parentNode = null;
    this.doc = doc;
    this.id = '';
    this.hidden = false;
    this.title = '';
    this.value = '';
    this.type = '';
    this.disabled = false;
    this._text = '';
    this.scrollIntoView = () => {};
    this.focus = () => {};
    this.onclick = null;
  }

  get firstChild() { return this.children[0] || null; }
  get lastChild() { return this.children[this.children.length - 1] || null; }

  appendChild(node) {
    if (node.parentNode) node.parentNode.removeChild(node);
    node.parentNode = this;
    this.children.push(node);
    return node;
  }

  append(...nodes) {
    for (const node of nodes) {
      if (node === null || node === undefined) continue;
      this.appendChild(typeof node === 'object' ? node : this.doc.createTextNode(String(node)));
    }
  }

  prepend(...nodes) {
    for (const node of nodes.reverse()) {
      if (node === null || node === undefined) continue;
      const child = typeof node === 'object' ? node : this.doc.createTextNode(String(node));
      child.parentNode = this;
      this.children.unshift(child);
    }
  }

  removeChild(node) {
    const index = this.children.indexOf(node);
    if (index >= 0) this.children.splice(index, 1);
    node.parentNode = null;
    return node;
  }

  remove() { if (this.parentNode) this.parentNode.removeChild(this); }

  setAttribute(name, value) {
    this.attributes[name] = String(value);
    if (name === 'id') {
      this.id = String(value);
      this.doc._ids.set(this.id, this);
    }
  }

  getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; }
  removeAttribute(name) { delete this.attributes[name]; }

  addEventListener(type, handler) { (this.listeners[type] = this.listeners[type] || []).push(handler); }
  removeEventListener() {}

  dispatch(type) { (this.listeners[type] || []).forEach((handler) => handler({ preventDefault() {}, target: this })); }

  closest(selector) {
    const wanted = selector.replace(/^\./, '');
    let node = this;
    while (node && node.nodeType === 1) {
      if ((node.className || '').split(/\s+/).includes(wanted)) return node;
      node = node.parentNode;
    }
    return null;
  }

  querySelectorAll() { return []; }
  querySelector() { return null; }

  set textContent(value) {
    this.children = [];
    this._text = value === null || value === undefined ? '' : String(value);
    if (this._text) this.appendChild(this.doc.createTextNode(this._text));
  }

  get textContent() { return this.children.map((child) => child.textContent).join(''); }
}

function createDocument() {
  const doc = {
    _ids: new Map(),
    title: '',
    listeners: {},
    createElement: (tag) => new Element(tag, doc),
    createElementNS: (ns, tag) => new Element(tag, doc),
    createTextNode: (text) => new TextNode(text),
    addEventListener: (type, handler) => { (doc.listeners[type] = doc.listeners[type] || []).push(handler); },
    getElementById(id) {
      if (doc._ids.has(id)) return doc._ids.get(id);
      const node = new Element('div', doc);
      node.setAttribute('id', id);  // registers itself in doc._ids
      return node;
    }
  };
  return doc;
}

module.exports = { createDocument, Element, TextNode };
