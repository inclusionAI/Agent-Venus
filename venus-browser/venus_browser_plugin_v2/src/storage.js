// IndexedDB retains full event history separately from the bounded model context.
export class RuntimeStore {
  async db() {
    if (!this.opening) this.opening = new Promise((resolve, reject) => {
      const r = indexedDB.open('venus-js-harness', 1);
      r.onupgradeneeded = () => { r.result.createObjectStore('states'); r.result.createObjectStore('handles'); };
      r.onsuccess = () => resolve(r.result); r.onerror = () => reject(r.error);
    });
    return this.opening;
  }
  async get(key, table = 'states') {
    const db = await this.db();
    return new Promise((resolve, reject) => {
      const r = db.transaction(table).objectStore(table).get(key);
      r.onsuccess = () => resolve(r.result); r.onerror = () => reject(r.error);
    });
  }
  async put(key, value, table = 'states') {
    const db = await this.db();
    await new Promise((resolve, reject) => {
      const t = db.transaction(table, 'readwrite'); t.objectStore(table).put(value, key);
      t.oncomplete = resolve; t.onerror = () => reject(t.error); t.onabort = () => reject(t.error);
    });
  }
}
export const store = new RuntimeStore();
