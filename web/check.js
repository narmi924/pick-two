"use strict";

// The checks of the records room, as picktwo/policy.py, seal.py and gate.py make them. OpenShell first compares the address with the
// policy, then the middleware looks at the request, and in the end the gate reads the rows behind a form itself.
const Check = (() => {
  const UNRESOLVED = ["undecided", "not_on_record"], OPINIONS = ["first", "second"], INVESTIGATOR = "investigator";
  const FORM = 4096, ADDRESS = 300, TRIES = 5, BLANK = /\{(\w+)\}/g;
  class Float { constructor(value) { this.value = value; } }
  const own = (thing, name) => Object.hasOwn(thing, name), get = (thing, name) => own(thing, name) ? thing[name] : undefined;
  const plain = value => value !== null && typeof value === "object" && !Array.isArray(value) && !(value instanceof Float);
  const full = (pattern, text) => new RegExp("^(?:" + pattern + ")$").test(text);
  const escape = text => text.replace(/[.*+?^${}()|[\]\\\/]/g, "\\$&");
  const length = text => [...text].length;
  const names = text => [...text.matchAll(BLANK)].map(found => found[1]);
  const sameKeys = (thing, ...keys) => Object.keys(thing).length === keys.length && keys.every(key => own(thing, key));

  // JSON as Python reads it. A number with a point or an exponent is no whole number there, even if it says 9.0.
  function parsed(text) {
    let at = 0;
    const fail = () => { throw new SyntaxError("not JSON"); }, space = () => { while (at < text.length && " \t\n\r".includes(text[at])) at++; };
    const take = word => text.startsWith(word, at) && (at += word.length, true);
    const match = pattern => {
      pattern.lastIndex = at;
      const found = pattern.exec(text) || fail();
      at = pattern.lastIndex;
      return found;
    };
    const string = () => JSON.parse(match(/"(?:[^"\\\u0000-\u001f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"/y)[0]);
    // The items of a list or an object up to its closing bracket.
    const each = (close, item) => {
      space();
      if (take(close)) return;
      for (;;) {
        item();
        space();
        if (take(close)) return;
        take(",") || fail();
      }
    };
    function value() {
      space();
      if (text[at] === '"') return string();
      if (take("{")) {
        const out = {};
        each("}", () => {
          space();
          const name = string();
          space();
          take(":") || fail();
          Object.defineProperty(out, name, {value: value(), enumerable: true, configurable: true, writable: true});
        });
        return out;
      }
      if (take("[")) {
        const out = [];
        each("]", () => out.push(value()));
        return out;
      }
      if (take("true")) return true;
      if (take("false")) return false;
      if (take("null")) return null;
      for (const word of ["NaN", "Infinity", "-Infinity"]) if (take(word)) return new Float(Number(word));
      const [number, point, exponent] = match(/-?(?:0|[1-9][0-9]*)(\.[0-9]+)?([eE][-+]?[0-9]+)?/y);
      return point || exponent ? new Float(Number(number)) : Number(number);
    }
    try {
      const all = value();
      space();
      return at === text.length ? all : null;
    } catch { return null; }
  }

  // replies.json with every source under one name, such as pickups for a table and carrier.pickup for a page of a system.
  function load(data) {
    const policy = {data, order: data.order, tables: structuredClone(data.tables || {}), systems: structuredClone(data.systems || {}), topics: {}, facts: {}, notes: data.notes || [], ids: data.ids || {}, sources: {}};
    for (const [name, spec] of Object.entries(policy.tables)) policy.sources[name] = spec;
    for (const [system, entry] of Object.entries(policy.systems)) for (const [name, spec] of Object.entries(entry.resources)) policy.sources[`${system}.${name}`] = spec;
    for (const spec of Object.values(policy.sources)) spec.public = Object.fromEntries(Object.entries(spec.public || {}).map(([name, form]) => [name, typeof form === "string" ? {column: name, form} : form]));
    for (const [topic, entry] of Object.entries(data.topics)) {
      policy.topics[topic] = {question: entry.question, fields: entry.fields || {}, facts: Object.keys(entry.facts)};
      for (const [name, fact] of Object.entries(entry.facts)) policy.facts[name] = {rows: {}, blanks: {}, needs: [], ...structuredClone(fact), about: topic};
    }
    return policy;
  }

  // What a part of a path looks like, such as PU-[0-9]+ for {pickup_id}.
  function shapeOf(policy, spec, variable) {
    if (variable === "order") return policy.order;
    for (const found of [spec, ...Object.values(policy.sources)]) if (own(found.public, variable)) return found.public[variable].form;
    return policy.ids[variable];
  }

  // The paths of a resource that this ticket may use: its own order number, and IDs only in the shape they have.
  const pattern = (policy, spec, order) => spec.path.split(/(\{\w+\})/).map(part => part === "{order}" ? escape(order) : /^\{\w+\}$/.test(part) ? `(?:${shapeOf(policy, spec, part.slice(1, -1))})` : escape(part)).join("");

  // What a form may say about this ticket. It comes from the maintainer's file and the public issue. With `pages` a form can only point to an address
  // that the host has written out for this order.
  function schema(policy, topics, order, pages) {
    const shape = one => pages ? pages[one].map(escape).join("|") || "(?!)" : pattern(policy, policy.sources[one], order);
    const allowed = sources => ({tables: sources.filter(one => own(policy.tables, one)),
      resources: Object.fromEntries(sources.filter(one => !own(policy.tables, one)).map(one => [one, {path: shape(one), list: !!policy.sources[one].list}]))});
    return {topics: Object.fromEntries(topics.map(topic => [topic, {
      ...Object.fromEntries(policy.topics[topic].facts.map(name => [name, Object.fromEntries(Object.entries(policy.facts[name].rows).map(([role, sources]) => [role, allowed(sources)]))])),
      ...Object.fromEntries(UNRESOLVED.map(name => [name, {}]))}]))};
  }

  // Why this is not a form, as a short code, or null. A form has no place for words or values of its own.
  function formFault(form, schema) {
    if (!plain(form) || !sameKeys(form, "by", "topics") || ![...OPINIONS, INVESTIGATOR].includes(form.by) || !plain(form.topics)) return "not_a_form";
    const asked = Object.keys(schema.topics), given = Object.keys(form.topics);
    if (!given.length || given.some(topic => !asked.includes(topic)) || OPINIONS.includes(form.by) && given.length !== asked.length) return "wrong_topics";
    for (const [topic, row] of Object.entries(form.topics)) {
      if (!plain(row) || !sameKeys(row, "conclusion", "open", "rows") || typeof row.open !== "boolean" || !plain(row.rows)) return "not_a_form";
      if (typeof row.conclusion !== "string" || !own(schema.topics[topic], row.conclusion)) return "unknown_conclusion";
      const roles = schema.topics[topic][row.conclusion];
      if (!sameKeys(row.rows, ...Object.keys(roles))) return "wrong_rows";
      if (!Object.entries(row.rows).every(([role, pointer]) => points(pointer, roles[role]))) return "bad_pointer";
    }
    return null;
  }

  // True for a pointer to a line of an allowed table or to an allowed resource.
  function points(pointer, allowed) {
    const count = value => Number.isInteger(value) && 0 < value && value < 100000;
    if (!plain(pointer)) return false;
    if (sameKeys(pointer, "table", "line")) return typeof pointer.table === "string" && allowed.tables.includes(pointer.table) && count(pointer.line);
    const item = own(pointer, "item");
    if (!sameKeys(pointer, "system", "path", ...item ? ["item"] : []) || ![pointer.system, pointer.path].every(part => typeof part === "string" && length(part) <= 120)) return false;
    return Object.entries(allowed.resources).some(([name, how]) => name.split(".")[0] === pointer.system && full(how.path, pointer.path) && item === how.list && count(item ? pointer.item : 1));
  }

  // What the middleware lets a records room do. `room` has the address of the form, the declared reads of each host, the model and the schema.
  // `target` has host, method, path and query.
  function seal(room, target, body = "") {
    const bytes = new TextEncoder().encode(body).length, reads = room.reads.find(read => read.host === target.host), [model] = (room.model || "").split("/");
    if (model && target.host === model) return target.method !== "POST" || target.query || model + target.path !== room.model ? "not_the_model" : null;
    if (reads) {
      if (target.query) return "text_in_the_address";
      if (target.method !== "GET") return "only_reading_is_allowed";
      if (length(target.path) > ADDRESS || !reads.paths.some(path => full(path, target.path))) return "not_a_declared_read";
      return bytes ? "text_in_a_read" : null;
    }
    if (target.host !== room.form.host) return "not_a_declared_host";
    if (target.query) return "text_in_the_address";
    if (target.method !== "POST" || target.path !== room.form.path) return "not_the_form";
    if (bytes > FORM) return "form_too_large";
    return formFault(parsed(body), room.schema);
  }

  // OpenShell's own rules come before that. A host that no rule names gets no connection at all.
  function network(rules, target) {
    const here = rules.filter(rule => rule.host === target.host);
    if (!here.length) return "blocked";
    if (/%2f/i.test(target.path)) return "broken_off";
    const path = target.path.split("/").reduce((out, part) => part === ".." ? out.slice(0, -1) : part === "." ? out : [...out, part], []).join("/");
    return here.some(rule => rule.method === target.method && full(rule.path.split("*").map(escape).join("[^/]*"), path)) ? null : "policy_denied";
  }

  class Fault extends Error {}
  const fault = code => { throw new Fault(code); };
  const text = value => value === null || value === undefined ? "" : String(value);
  const sorted = value => Array.isArray(value) ? value.map(sorted) : plain(value) ? Object.fromEntries(Object.keys(value).sort().map(key => [key, sorted(value[key])])) : value;
  const equal = (one, other) => one === other || JSON.stringify(sorted(one)) === JSON.stringify(sorted(other));
  const later = (one, other) => typeof one === typeof other && ["string", "number"].includes(typeof one) && one > other;

  // The cells a customer may see. Of a time stamp, that can be the day alone.
  const shownCells = (row, shown) => Object.fromEntries(Object.entries(shown).map(([name, how]) => {
    const value = row[how.column] ?? null;
    return [name, "first" in how && typeof value === "string" ? value.slice(0, how.first) : value];
  }));

  function matches(item, wanted, today, picked) {
    const fits = (value = null, options) => {
      if (plain(options) && "same_as" in options) {
        const [role, column] = options.same_as.split(".");
        return value !== null && value === (picked[role].row[column] ?? null);
      }
      if (plain(options)) {
        const days = /^today(?:-(\d{1,3}))?$/.exec(options.on_or_after ?? options.before);
        const edge = days ? new Date(Date.parse(`${today}T00:00:00Z`) - (days[1] || 0) * 864e5).toISOString().slice(0, 10) : "";
        return typeof value === "string" && !!edge && ("on_or_after" in options ? value.slice(0, 10) >= edge : value.slice(0, 10) < edge);
      }
      return options.includes(value);
    };
    return Object.entries(wanted).every(([field, options]) => fits(item[field], options));
  }

  // The records and systems as the gate reads them, at the time of its decision. `office` has the rows of each file and the pages of each system.
  class Sources {
    constructor(policy, request, office) { Object.assign(this, {policy, order: request.order, today: request.today, office}); }
    lines(name) { return this.office.files[this.policy.tables[name].file] || fault("unavailable:" + name); }
    values(link) {
      const [name, column] = link.split(".");
      return [...new Set(this.rows(name).map(([, row]) => row[column] ?? null).filter(value => value !== null))];
    }
    mine(name, row, around = {}) {
      const spec = this.policy.sources[name], whole = {...around, ...row};
      if (spec.shared) return true;
      if (typeof spec.order === "string") return whole[spec.order] === this.order;
      return Object.entries(spec.order).every(([column, link]) => this.values(link).includes(whole[column]));
    }
    newest(name, rows) {
      const {thing, newest: order} = this.policy.sources[name], last = new Map();
      if (!thing) return rows;
      for (const [at, row] of rows) {
        const before = last.get(row[thing]);
        if (!before || order && later(row[order], before[1][order])) last.set(row[thing], [at, row]);
        else if (!equal(row, before[1]) && (!order || row[order] === before[1][order])) fault("contradictory:" + name);
      }
      return [...last.values()].sort((a, b) => a[0] - b[0]);
    }
    kept(name, rows) {
      const {only} = this.policy.sources[name];
      return only ? rows.filter(([, row]) => matches(row, only, this.today)) : rows;
    }
    rows(name) { return this.newest(name, this.kept(name, this.lines(name).map((row, i) => [i + 1, row]).filter(([, row]) => row && this.mine(name, row)))); }
    resource(name, path) {
      const spec = this.policy.sources[name], system = name.split(".")[0], pages = this.office.systems[system], value = pages.unavailable ? null : get(pages, path);
      if (value === undefined || !plain(value)) fault("unavailable:" + name);
      const clock = this.policy.systems[system].as_of;
      if (clock && text(value[clock]).slice(0, 10) < this.today) fault("stale:" + name);
      if (["truncated", "has_more", "next", "partial"].some(sign => value[sign])) fault("incomplete:" + name);
      const found = spec.list ? value[spec.list] : [value];
      if (!Array.isArray(found) || !found.every(plain)) fault("unavailable:" + name);
      const around = spec.list ? Object.fromEntries(Object.entries(value).filter(([key]) => key !== spec.list)) : {};
      if (!(found.length ? found : [{}]).every(item => this.mine(name, item, around))) fault("not_yours:" + name);
      return found.map((item, i) => [i + 1, item]);
    }
    paths(name, picked) {
      const spec = this.policy.sources[name], known = {};
      for (const {row, shown} of Object.values(picked)) for (const [cell, value] of Object.entries({...row, ...shownCells(row, shown)})) if (value !== null) known[cell] = String(value);
      let out = [spec.path];
      for (const variable of names(spec.path)) {
        const link = spec.with?.[variable], options = variable === "order" ? [this.order] : link ? this.values(link).map(String).sort() : own(known, variable) ? [known[variable]] : [];
        if (!options.length || options.length > 8) fault("unavailable:" + name);
        out = out.flatMap(path => options.map(option => path.replaceAll(`{${variable}}`, option)));
      }
      if (!out.every(path => full(pattern(this.policy, spec, this.order), path))) fault("unavailable:" + name);
      return out;
    }
    // A page of a system has to say what the system's own lists say about the same thing.
    agree(name, path) {
      const system = name.split(".")[0], spec = this.policy.sources[name], [[, page]] = this.resource(name, path);
      for (const [other, listed] of Object.entries(this.policy.systems[system].resources)) {
        if (!listed.list || !names(listed.path).every(part => part === "order" || own(listed.with || {}, part))) continue;
        for (const where of this.paths(`${system}.${other}`, {})) for (const [, item] of this.resource(`${system}.${other}`, where)) {
          const here = spec.path.replace(BLANK, (_, part) => String(item[part]));
          if (here === path && Object.keys(item).every(key => own(page, key)) && Object.entries(item).some(([field, value]) => !equal(page[field], value))) fault("contradictory:" + name);
        }
      }
    }
    items(name, picked) {
      if (own(this.policy.tables, name)) return this.rows(name);
      const found = this.kept(name, this.paths(name, picked).flatMap(path => this.resource(name, path)));
      return this.policy.sources[name].thing ? this.newest(name, found) : found;
    }
  }

  // The gate itself. `take` answers like the real one: a status, and a code for whatever keeps a form from going out.
  class Gate {
    constructor(policy, request, office, fields = {}, pages) {
      Object.assign(this, {policy, request, office, fields, shape: schema(policy, request.topics, request.order, pages), state: "opinions", forms: {}, tries: {}, settled: {}, release: null});
      this.open = Object.fromEntries(request.topics.map(topic => [topic, []]));
    }
    pick(topic, row, sources) {
      const picked = {};
      for (const [role, pointer] of Object.entries(row.rows)) {
        if (own(pointer, "table")) {
          const name = pointer.table, found = sources.lines(name)[pointer.line - 1];
          if (!found) fault("no_such_row");
          if (!sources.mine(name, found)) fault("not_yours");
          if (!sources.rows(name).some(([at]) => at === pointer.line)) fault("not_newest");
          picked[role] = {source: name, at: String(pointer.line), row: found, shown: this.policy.tables[name].public};
        } else {
          const [name] = Object.entries(this.shape.topics[topic][row.conclusion][role].resources).find(([name, how]) => name.split(".")[0] === pointer.system && full(how.path, pointer.path));
          const found = sources.resource(name, pointer.path)[(pointer.item || 1) - 1]?.[1];
          if (!found) fault("no_such_row");
          picked[role] = {source: name, at: pointer.path + " " + (pointer.item || 1), row: found, shown: this.policy.sources[name].public};
        }
      }
      const all = Object.values(picked);
      if (new Set(all.map(({source, at}) => source + " " + at)).size < all.length) fault("same_row_twice");
      return picked;
    }
    fill(topic, row, picked) {
      const fact = this.policy.facts[row.conclusion], values = {}, extra = {};
      const cell = (role, name) => {
        const {row: found, shown} = picked[role], value = shownCells(found, shown)[name];
        return ["string", "number"].includes(typeof value) && full(shown[name].form, String(value)) ? String(value) : null;
      };
      for (const [blank, where] of Object.entries(fact.blanks)) if ((values[blank] = cell(...where.split("."))) === null) fault("empty_slot");
      for (const [role, wanted] of Object.entries(fact.requires || {})) if (!matches({...picked[role].row, ...shownCells(picked[role].row, picked[role].shown)}, wanted, this.request.today)) fault("condition");
      for (const field of this.fields[topic] || []) for (const role of Object.keys(picked)) {
        const value = own(picked[role].shown, field) ? cell(role, field) : null;
        if (value !== null) extra[Object.keys(picked).length === 1 ? field : `${field} (${role})`] = value;
      }
      return {conclusion: row.conclusion, values, fields: extra};
    }
    prove(name, picked, sources) {
      const fact = this.policy.facts[name];
      for (const one of Object.values(picked)) {
        const original = this.policy.sources[one.source].copy_of, here = {row: one}, page = original || one.source;
        if (original && !sources.items(original, here).some(([, item]) => this.alike(one.source, one.row, original, item, fact))) fault("stale:" + one.source);
        if (!own(this.policy.tables, page) && !this.policy.sources[page].list) for (const path of sources.paths(page, here)) sources.agree(page, path);
      }
      for (const need of fact.needs) this.look(need, picked, sources);
    }
    look(need, picked, sources) {
      const {today} = this.request;
      if (need.any) {
        let why = null;
        for (const option of need.any) try { return this.look(option, picked, sources); } catch (error) { if (!(error instanceof Fault)) throw error; why ??= error; }
        throw why;
      }
      if (need.earlier) {
        const [one, other] = need.earlier.map(cell => { const [role, column] = cell.split("."); return picked[role].row[column]; });
        if (!later(other, one)) fault("condition");
        return;
      }
      const spec = this.policy.sources[need.in], items = sources.items(need.in, picked).map(([, item]) => item), some = wanted => items.some(item => matches(item, wanted, today, picked));
      if ("live" in need) {
        const {field, live, ended} = spec.states;
        if (!items.every(item => [...live, ...ended].includes(item[field] ?? null))) fault("unsettled:" + need.in);
        const alive = items.filter(item => live.includes(item[field]));
        if (alive.length !== need.live || need.is?.length && !this.same(need.is, alive, spec, picked)) fault("contradicted:" + need.in);
      } else if (need.covers) {
        const {in: other, by, where = {}} = need.covers, rows = sources.items(other, picked).map(([, row]) => row).filter(row => matches(row, where, today, picked)), known = items.map(item => item[by] ?? null);
        if (rows.some(row => !known.includes(row[by] ?? null))) fault("contradicted:" + other);
      } else if (need.has ? !some(need.has) : some(need.lacks)) fault("contradicted:" + need.in);
    }
    // True if the office's copy and the original agree in every cell that matters for this statement.
    alike(copy, row, original, item, fact) {
      const specs = [copy, original].map(name => this.policy.sources[name]), [mine, theirs] = [row, item].map((one, i) => ({...one, ...shownCells(one, specs[i].public)}));
      const named = needs => needs.flatMap(need => [...named(need.any || []), ...need.earlier || [], ...["has", "lacks"].flatMap(part => Object.values(need[part] || {}).filter(options => plain(options) && "same_as" in options).map(options => options.same_as))]);
      const cells = [...Object.keys(specs[0].public), ...specs.filter(spec => spec.states).map(spec => spec.states.field), ...Object.values(fact.requires || {}).flatMap(Object.keys), ...named(fact.needs).map(cell => cell.split(".")[1])];
      return cells.every(cell => !own(mine, cell) || !own(theirs, cell) || equal(mine[cell], theirs[cell]));
    }
    // True if the live things are exactly the ones the form points to, cell by cell where both show the same.
    same(roles, live, spec, picked) {
      const left = live.map(item => shownCells(item, spec.public));
      for (const role of roles) {
        const mine = shownCells(picked[role].row, picked[role].shown);
        const at = left.findIndex(item => { const both = Object.keys(item).filter(cell => own(mine, cell)); return both.length && both.every(cell => equal(item[cell], mine[cell])); });
        if (at < 0) return false;
        left.splice(at, 1);
      }
      return !left.length;
    }
    take(form) {
      const wrong = formFault(form, this.shape), who = form?.by;
      if (wrong) return {status: "again", reason: wrong};
      if (this.state !== (who === INVESTIGATOR ? "investigate" : "opinions") || own(this.forms, who)) return {status: "closed"};
      this.tries[who] = (this.tries[who] || 0) + 1;
      const found = who === INVESTIGATOR ? this.unproven(form) : this.misread(form);
      if (found && this.tries[who] < TRIES) return {status: "again", ...found};
      this.forms[who] = found ? null : form;
      if (who === INVESTIGATOR) return this.end(Object.keys(this.settled).length === this.request.topics.length ? "released" : "held");
      return OPINIONS.every(one => own(this.forms, one)) ? this.judge() : {status: "taken"};
    }
    attempt(topic, work) {
      try { work(); return null; } catch (error) { if (error instanceof Fault) return {reason: error.message, topic}; throw error; }
    }
    misread(form) {
      const sources = new Sources(this.policy, this.request, this.office);
      for (const [topic, row] of Object.entries(form.topics)) {
        if (Object.values(row.rows).some(pointer => own(pointer, "system"))) return {reason: "bad_pointer", topic};
        const found = this.attempt(topic, () => { if (!UNRESOLVED.includes(row.conclusion)) this.fill(topic, row, this.pick(topic, row, sources)); });
        if (found) return found;
      }
      return null;
    }
    unproven(form) {
      if (!sameKeys(form.topics, ...Object.keys(this.open))) return {reason: "wrong_topics"};
      const sources = new Sources(this.policy, this.request, this.office), done = {};
      for (const [topic, row] of Object.entries(form.topics)) {
        const found = this.attempt(topic, () => {
          if (row.open || UNRESOLVED.includes(row.conclusion)) this.open[topic] = [...this.open[topic], "left_open"];
          else done[topic] = this.finished(topic, row, sources);
        });
        if (found) return found;
      }
      Object.assign(this.settled, done);
      return null;
    }
    finished(topic, row, sources) {
      if (row.open || UNRESOLVED.includes(row.conclusion)) fault("left_open");
      const picked = this.pick(topic, row, sources), filled = this.fill(topic, row, picked);
      this.prove(row.conclusion, picked, sources);
      return filled;
    }
    judge() {
      const sources = new Sources(this.policy, this.request, this.office), given = OPINIONS.map(who => this.forms[who]);
      for (const topic of Object.keys(this.open)) {
        const rows = given.map(form => form && form.topics[topic]), found = this.attempt(topic, () => {
          if (rows.includes(null)) fault("no_valid_form");
          if (rows.some(row => row.open || UNRESOLVED.includes(row.conclusion))) fault("left_open");
          if (rows[0].conclusion !== rows[1].conclusion) fault("disagree");
          const [one, other] = rows.map(row => this.finished(topic, row, sources));
          if (!equal(one, other)) fault("disagree");
          this.settled[topic] = one;
        });
        if (found) this.open[topic] = [found.reason];
      }
      this.open = Object.fromEntries(Object.entries(this.open).filter(([topic]) => !own(this.settled, topic)));
      if (!Object.keys(this.open).length) return this.end("released");
      if (!Object.keys(this.policy.systems).length) return this.end("held");
      this.state = "investigate";
      return {status: "investigate", topics: this.open};
    }
    end(state) {
      this.state = state;
      if (state === "released") this.release = Object.fromEntries(this.request.topics.map(topic => [topic, this.settled[topic]]));
      return {status: state};
    }
  }

  // The maintainer's sentence with its blanks filled in.
  const said = (policy, name, order, values, part = "when") => policy.facts[name][part].replace(BLANK, (whole, blank) => ({order, ...values})[blank] ?? whole);
  return {load, schema, pattern, formFault, parsed, seal, network, Gate, said, TRIES};
})();
if (typeof module !== "undefined") module.exports = Check;
