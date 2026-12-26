"""In-memory graph store with edge-level visibility (E26).

Used by the tests, the demo and as the reference implementation of the
visibility rule; the Neo4j store must answer every query identically.

Visibility: a mention or attribute value is visible when its document is;
a relation is visible when at least one evidence item is AND both endpoints
are visible; only the visible evidence is returned. Labels are rebuilt from
visible mentions, so a name seen only in a hidden document never leaks.
"""
from __future__ import annotations

import contextlib
import threading
import unicodedata
from collections import Counter

from model import (HIDDEN_ATTRS, KEY_ONLY_ATTR, RECORD_KIND, SUBTYPE_ATTR, WEAK_METHODS,
                   AttributeValue, Document, Entity, Evidence, Mention, Relation)


class StoreError(ValueError):
    pass


def _words(text: str) -> list[str]:
    folded = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in folded if unicodedata.category(c) != "Mn").split()


def _rel_key(r: Relation) -> tuple:
    a, b = (r.a, r.b)
    return (r.type, a, b, r.start or "", r.end or "")


def _most_common(counts: Counter) -> str:
    """The most frequent value; a tie goes by name, not by storage order."""
    return min(counts, key=lambda v: (-counts[v], v))


def _visible_subtype(attrs) -> str:
    """The subtype most of the given (visible) documents give; ties by name."""
    counts = Counter(a.value for a in attrs if a.name == SUBTYPE_ATTR)
    return _most_common(counts) if counts else ""


def with_subtype_attribute(doc_id: str, entities: list[Entity]) -> list[Entity]:
    """Entities as stored for a document: the subtype the document gives one is
    also kept as that document's attribute, the only form views read it in."""
    out = []
    for e in entities:
        attrs = [a for a in e.attributes if a.name != SUBTYPE_ATTR]
        if e.subtype:
            attrs.append(AttributeValue(SUBTYPE_ATTR, e.subtype, doc_id, None))
        out.append(Entity(e.id, e.type, e.subtype, e.label, attrs, e.status, e.merged_into))
    return out


class MemoryGraphStore:
    def __init__(self):
        self._lock = threading.RLock()
        # Grows at the end of every write (also a failed one): what was read while it
        # stayed the same was read whole (the cache of the records' rows, service.py).
        self.revision = 0
        self._reset()

    @contextlib.contextmanager
    def _write(self):
        with self._lock:
            try:
                yield
            finally:
                self.revision += 1

    def _reset(self) -> None:
        self.documents: dict[str, Document] = {}
        self.entities: dict[str, Entity] = {}
        self.mentions: dict[str, Mention] = {}
        self.relations: dict[str, Relation] = {}
        self._mentions_of: dict[str, set[str]] = {}
        self._rels_of: dict[str, set[str]] = {}
        self._rel_by_key: dict[tuple, str] = {}
        self._doc_mentions: dict[str, set[str]] = {}
        self._doc_rels: dict[str, set[str]] = {}
        self._doc_attr_entities: dict[str, set[str]] = {}
        self._by_path: dict[tuple[str, str], str] = {}  # (corpus_id, source_path) -> doc_id
        self._name_words: dict[str, Counter] = {}  # folded mention word -> entity id counts

    def _index_mention(self, m: Mention, sign: int) -> None:
        for word in set(_words(m.text)):
            counts = self._name_words.setdefault(word, Counter())
            counts[m.entity_id] += sign
            if counts[m.entity_id] <= 0:
                del counts[m.entity_id]
                if not counts:
                    del self._name_words[word]

    def entities_with_words(self, words) -> set[str]:
        """Ids of entities one of whose mentions contains any of `words` (folded)."""
        with self._lock:
            out = set()
            for word in words:
                out.update(self._name_words.get(word, ()))
            return out

    def doc_ids_by_path(self, corpus_id: str, path: str, tree: bool = False,
                        keep_exact: bool = False) -> list[str]:
        """Documents at `path` (and, with tree, below it) in one corpus."""
        with self._lock:
            out = []
            if not keep_exact and (corpus_id, path) in self._by_path:
                out.append(self._by_path[(corpus_id, path)])
            if tree:
                prefix = path.rstrip("/") + "/"
                out += [doc_id for (c, p), doc_id in self._by_path.items()
                        if c == corpus_id and p.startswith(prefix)]
            return out

    def load_snapshot(self, documents, entities, mentions, relations) -> None:
        """Replace the whole content (used to mirror a persistent store)."""
        with self._write():
            self._reset()
            for d in documents:
                self.documents[d.doc_id] = d
                self._by_path[(d.corpus_id, d.source_path)] = d.doc_id
            for e in entities:
                self.entities[e.id] = e
                for a in e.attributes:
                    self._doc_attr_entities.setdefault(a.doc_id, set()).add(e.id)
            for m in mentions:
                self.mentions[m.id] = m
                self._mentions_of.setdefault(m.entity_id, set()).add(m.id)
                self._doc_mentions.setdefault(m.doc_id, set()).add(m.id)
                self._index_mention(m, 1)
            for r in relations:
                self.relations[r.id] = r
                self._rel_by_key[_rel_key(r)] = r.id
                for node in (r.a, r.b):
                    self._rels_of.setdefault(node, set()).add(r.id)
                for ev in r.evidence:
                    self._doc_rels.setdefault(ev.doc_id, set()).add(r.id)

    # -- writes ----------------------------------------------------------------

    def put_document(self, doc: Document, entities: list[Entity], mentions: list[Mention],
                     relations: list[Relation]) -> dict:
        """Replace everything previously derived from this document."""
        entities = with_subtype_attribute(doc.doc_id, entities)
        with self._write():
            self.drop_document(doc.doc_id)
            self.documents[doc.doc_id] = doc
            self._by_path[(doc.corpus_id, doc.source_path)] = doc.doc_id
            for e in entities:
                self._upsert_entity(e, doc.doc_id)
                for a in e.attributes:
                    self._doc_attr_entities.setdefault(a.doc_id, set()).add(e.id)
            for m in mentions:
                if m.doc_id != doc.doc_id or m.entity_id not in self.entities:
                    raise StoreError("mention %s must belong to this document and a known entity"
                                     % m.id)
                if m.id in self.mentions:
                    raise StoreError("mention id %s is already used" % m.id)
                self.mentions[m.id] = m
                self._mentions_of.setdefault(m.entity_id, set()).add(m.id)
                self._doc_mentions.setdefault(doc.doc_id, set()).add(m.id)
                self._index_mention(m, 1)
            for r in relations:
                if r.a not in self.entities or r.b not in self.entities:
                    raise StoreError("relation %s connects unknown entities" % r.id)
                if any(ev.doc_id != doc.doc_id for ev in r.evidence) or not r.evidence:
                    raise StoreError("relation %s needs evidence from this document" % r.id)
                existing = self.relations.get(r.id)
                if existing is not None and _rel_key(existing) != _rel_key(r):
                    raise StoreError("relation id %s is already used" % r.id)
                self._add_relation(r)
            return {"entities": len(entities), "mentions": len(mentions),
                    "relations": len(relations)}

    def _upsert_entity(self, e: Entity, doc_id: str | None = None) -> None:
        cur = self.entities.get(e.id)
        if cur is None:
            self.entities[e.id] = Entity(e.id, e.type, e.subtype, e.label, list(e.attributes),
                                         e.status, e.merged_into)
            return
        if cur.type != e.type:
            raise StoreError("entity %s already exists with type %s" % (e.id, cur.type))
        cur.subtype = cur.subtype or e.subtype
        if doc_id is not None and all(a.doc_id == doc_id for a in e.attributes) \
                and e.id not in self._doc_attr_entities.get(doc_id, ()):
            # Nothing of this document is on it yet, so nothing to skip: a shared
            # entity (an institution of thousands of records) is not rescanned.
            cur.attributes += e.attributes
            return
        seen = {(a.name, a.value, a.doc_id) for a in cur.attributes}
        cur.attributes += [a for a in e.attributes if (a.name, a.value, a.doc_id) not in seen]

    def _add_relation(self, r: Relation) -> None:
        key = _rel_key(r)
        existing_id = self._rel_by_key.get(key)
        fresh = existing_id is not None and not any(
            existing_id in self._doc_rels.get(ev.doc_id, ()) for ev in r.evidence)
        for ev in r.evidence:
            self._doc_rels.setdefault(ev.doc_id, set()).add(existing_id or r.id)
        if existing_id:
            cur = self.relations[existing_id]
            if fresh:
                cur.evidence += r.evidence
                return
            seen = {(ev.doc_id, ev.quote) for ev in cur.evidence}
            cur.evidence += [ev for ev in r.evidence if (ev.doc_id, ev.quote) not in seen]
            return
        self.relations[r.id] = Relation(r.id, r.type, r.a, r.b, r.start, r.end, r.raw_label,
                                        list(r.evidence))
        self._rel_by_key[key] = r.id
        for node in (r.a, r.b):
            self._rels_of.setdefault(node, set()).add(r.id)

    def drop_document(self, doc_id: str) -> bool:
        with self._write():
            gone = self.documents.pop(doc_id, None)
            existed = gone is not None
            if gone is not None and self._by_path.get((gone.corpus_id, gone.source_path)) == doc_id:
                del self._by_path[(gone.corpus_id, gone.source_path)]
            touched = set()
            for mid in self._doc_mentions.pop(doc_id, set()):
                m = self.mentions.pop(mid, None)
                if m is not None:
                    self._mentions_of.get(m.entity_id, set()).discard(mid)
                    self._index_mention(m, -1)
                    touched.add(m.entity_id)
            for eid in self._doc_attr_entities.pop(doc_id, set()):
                e = self.entities.get(eid)
                if e is not None:
                    e.attributes = [a for a in e.attributes if a.doc_id != doc_id]
                    touched.add(eid)
            for rid in self._doc_rels.pop(doc_id, set()):
                r = self.relations.get(rid)
                if r is None:
                    continue
                r.evidence = [ev for ev in r.evidence if ev.doc_id != doc_id]
                touched.update((r.a, r.b))
                if not r.evidence:
                    self._remove_relation(rid)
            for eid in touched:
                e = self.entities.get(eid)
                if e is not None and not self._mentions_of.get(eid) and not e.attributes \
                        and not self._rels_of.get(eid):
                    self.entities.pop(eid)
                    self._mentions_of.pop(eid, None)
                    self._rels_of.pop(eid, None)
            return existed

    def _remove_relation(self, rid: str) -> None:
        r = self.relations.pop(rid)
        self._rel_by_key.pop(_rel_key(r), None)
        for node in (r.a, r.b):
            self._rels_of.get(node, set()).discard(rid)

    def set_acl(self, doc_id: str, acl: dict | None) -> bool:
        return bool(self.set_acls([doc_id], acl))

    def set_acls(self, doc_ids: list[str], acl: dict | None) -> int:
        """Give every listed document this ACL; returns how many of them exist.
        One that has it already is not written (and does not move `revision`)."""
        with self._lock:
            docs = [self.documents[d] for d in doc_ids if d in self.documents]
            changed = [doc for doc in docs if doc.acl != acl]
            if changed:
                with self._write():
                    for doc in changed:
                        doc.acl = acl
            return len(docs)

    def merge_entities(self, keep: str, drop: str) -> None:
        """Fold `drop` into `keep` (entity resolution). The dropped id stays as a
        tombstone pointing to the survivor so the merge can be audited and undone."""
        with self._write():
            if keep == drop or keep not in self.entities or drop not in self.entities:
                raise StoreError("merge needs two different known entities")
            k, d = self.entities[keep], self.entities[drop]
            if k.type != d.type:
                raise StoreError("cannot merge %s into %s" % (d.type, k.type))
            for mid in self._mentions_of.pop(drop, set()):
                self._index_mention(self.mentions[mid], -1)
                self.mentions[mid].entity_id = keep
                self._index_mention(self.mentions[mid], 1)
                self._mentions_of.setdefault(keep, set()).add(mid)
            seen = {(a.name, a.value, a.doc_id) for a in k.attributes}
            k.attributes += [a for a in d.attributes if (a.name, a.value, a.doc_id) not in seen]
            for a in d.attributes:
                self._doc_attr_entities.setdefault(a.doc_id, set()).add(keep)
            d.attributes = []
            for rid in list(self._rels_of.pop(drop, set())):
                r = self.relations.get(rid)
                if r is None:
                    continue
                self._remove_relation(rid)
                a = keep if r.a == drop else r.a
                b = keep if r.b == drop else r.b
                if a != b:
                    self._add_relation(Relation(r.id, r.type, a, b, r.start, r.end, r.raw_label,
                                                r.evidence))
            d.status, d.merged_into = "merged", keep

    def revive_entity(self, eid: str) -> None:
        """Turn a merge tombstone back into an active (still empty) entity; undoing
        a merge then re-puts its documents onto it."""
        with self._write():
            e = self.entities.get(eid)
            if e is None or e.status != "merged":
                raise StoreError("%s is not a merged entity" % eid)
            e.status, e.merged_into = "active", None

    # -- reads -----------------------------------------------------------------

    def view(self, scope, include_weak: bool = False) -> "MemoryView":
        return MemoryView(self, scope, include_weak)

    def counts(self) -> dict:
        with self._lock:
            return {"documents": len(self.documents), "entities": len(self.entities),
                    "mentions": len(self.mentions), "relations": len(self.relations)}


class GraphView:
    """The part of the graph one caller may see, computed per request.

    Backends only fetch raw records (_load_*); every visibility decision is
    made here, so the memory and the Neo4j store cannot drift apart."""

    def __init__(self, scope, include_weak: bool):
        self.scope = scope
        self.include_weak = include_weak
        self._doc_ok: dict[str, bool] = {}
        self._docs: dict[str, Document] = {}
        self._node_cache: dict[str, dict | None] = {}
        self._rel_cache: dict[str, list[Relation]] = {}

    # backend hooks ---------------------------------------------------------
    def _load_documents(self, doc_ids: list[str]) -> dict[str, Document]:
        raise NotImplementedError

    def _load_nodes(self, eids: list[str]) -> dict[str, tuple[Entity, list[Mention]]]:
        raise NotImplementedError

    def _load_relations_of(self, eid: str) -> list[Relation]:
        raise NotImplementedError

    def _load_relations_of_many(self, eids: list[str]) -> dict[str, list[Relation]]:
        return {eid: self._load_relations_of(eid) for eid in eids}

    def _iter_entity_ids(self, types=None, subtypes=None):
        raise NotImplementedError

    def _iter_relations(self, types=None):
        raise NotImplementedError

    def _load_doc_mentions(self, doc_ids: list[str], subtypes: set[str]
                           ) -> dict[str, list[tuple[str, Mention]]]:
        """{doc_id: [(subtype, mention)]}: the mentions in these documents of the
        entities of these subtypes."""
        raise NotImplementedError

    def document_refs(self, doc_ids, subtypes, limit: int = 3) -> dict[str, dict[str, list[str]]]:
        """What each visible document itself states of the given identifier
        subtypes (its file or case number), as written, in reading order:
        {doc_id: {subtype: [text, ...]}}. Derived from the document's own
        mentions only, so it reveals nothing beyond the document."""
        subtypes = {s for s in subtypes or () if s}
        if not subtypes:
            return {}
        self._check_docs(doc_ids)
        ids = sorted(d for d in doc_ids if self._doc_ok.get(d))
        if not ids:
            return {}
        out = {}
        for doc_id, hits in self._load_doc_mentions(ids, subtypes).items():
            if not self._doc_ok.get(doc_id):
                continue
            refs: dict[str, list[str]] = {}
            for subtype, m in sorted(hits, key=lambda h: (h[1].page or 0, h[1].start or 0)):
                text = " ".join((m.text or "").split())
                values = refs.setdefault(subtype, [])
                if text and text not in values and len(values) < limit:
                    values.append(text)
            refs = {k: v for k, v in refs.items() if v}
            if refs:
                out[doc_id] = refs
        return out

    # shared logic ----------------------------------------------------------
    def _check_docs(self, doc_ids) -> None:
        missing = sorted({d for d in doc_ids if d not in self._doc_ok})
        if not missing:
            return
        found = self._load_documents(missing)
        for d in missing:
            doc = found.get(d)
            self._doc_ok[d] = doc is not None and self.scope.allows(doc)
            if self._doc_ok[d]:
                self._docs[d] = doc

    def prefetch(self, eids) -> None:
        missing = sorted({e for e in eids if e not in self._node_cache})
        if not missing:
            return
        loaded = self._load_nodes(missing)
        self._check_docs({m.doc_id for _, ms in loaded.values() for m in ms}
                         | {a.doc_id for e, _ in loaded.values() for a in e.attributes})
        for eid in missing:
            self._node_cache[eid] = self._build_node(*loaded[eid]) if eid in loaded else None

    def _build_node(self, e: Entity, mentions: list[Mention]) -> dict | None:
        if e.status != "active":
            return None
        mentions = [m for m in mentions if self._doc_ok.get(m.doc_id)]
        attrs = [a for a in e.attributes if self._doc_ok.get(a.doc_id)]
        if not mentions and not attrs:
            return None
        surfaces = Counter(m.text for m in mentions)
        name = [a.value for a in attrs if a.name == "name"]
        label = _most_common(surfaces) if surfaces else (name[0] if name else e.id)
        within = Counter(a.value for a in attrs if a.name == "within")
        if within:
            # "102. számú zárka (Kőhegyi Intézet)": the container, as a visible
            # document names it, tells apart places that share a name.
            label = "%s (%s)" % (label, _most_common(within))
        elif "@doc:" in e.id:
            # A document-local place or thing ("101. számú zárka" of a list that
            # names no institution): its document tells it apart.
            doc = self._docs.get(e.id.rsplit("@doc:", 1)[1])
            if doc is not None:
                label = "%s (%s)" % (label, doc.title or doc.source_path.rsplit("/", 1)[-1])
        node = {"id": e.id, "type": e.type,
                # Only what readable documents say: another document may type the
                # same person (an inmate) for readers of that document alone.
                "subtype": _visible_subtype(attrs), "label": label,
                "aliases": sorted(surfaces), "mentions": len(mentions),
                "documents": sorted({m.doc_id for m in mentions} | {a.doc_id for a in attrs}),
                "attributes": [{"name": a.name, "value": a.value, "doc_id": a.doc_id,
                                "page": a.page}
                               for a in sorted(attrs, key=lambda a: (a.name, a.value, a.doc_id))
                               if a.name not in HIDDEN_ATTRS]}
        if any(a.name == KEY_ONLY_ATTR for a in attrs):
            # A visible record of this person may be linked by a strong key only:
            # name-based joining must leave it alone (namesakes.py).
            node["link_rule"] = "key_only"
        return node

    def node(self, eid: str) -> dict | None:
        if eid not in self._node_cache:
            self.prefetch([eid])
        return self._node_cache[eid]

    def records_naming(self, eids) -> set[str]:
        """The visible structured records (one row of an export each) that name
        one of the visible entities `eids`. What one row names belongs together
        even where no relation joins them (an ODIN entry and its institution)."""
        eids = sorted({e for e in eids or () if self.node(e) is not None})
        if not eids:
            return set()
        docs = {m.doc_id for _, mentions in self._load_nodes(eids).values() for m in mentions}
        self._check_docs(docs)
        return {d for d in docs if self._doc_ok.get(d) and self._docs[d].kind == RECORD_KIND}

    def name_candidates(self, words) -> set[str] | None:
        """Entity ids that may carry one of these name words; None: unknown, scan all."""
        return None

    def _iter_record_docs(self, corpus_ids) -> list[Document]:
        """Every structured record document of these corpora (visibility unchecked)."""
        raise NotImplementedError

    def _load_record_quotes(self, doc_ids) -> dict[str, str]:
        """{doc_id: the quote of one relation the record states}: its text."""
        raise NotImplementedError

    def record_documents(self) -> list[Document]:
        """The visible structured record documents (one export row each), by path."""
        out = []
        for doc in self._iter_record_docs(sorted(self.scope.corpus_ids)):
            ok = self._doc_ok.get(doc.doc_id)
            if ok is None:
                ok = self._doc_ok[doc.doc_id] = self.scope.allows(doc)
                if ok:
                    self._docs[doc.doc_id] = doc
            if ok:
                out.append(doc)
        return sorted(out, key=lambda d: d.source_path)

    def record_quotes(self, doc_ids) -> dict[str, str]:
        """The text of visible records kept before their row was (52/10)."""
        ids = [d for d in doc_ids if self._doc_ok.get(d)]
        return self._load_record_quotes(ids) if ids else {}

    def _edge(self, r: Relation) -> dict | None:
        if r.type in getattr(self.scope, "hidden_relations", ()):
            return None
        evidence = [ev for ev in r.evidence if self._doc_ok.get(ev.doc_id)]
        if not evidence:
            return None
        weak = all(ev.method in WEAK_METHODS for ev in evidence)
        if weak and not self.include_weak:
            return None
        if self.node(r.a) is None or self.node(r.b) is None:
            return None
        return {"id": r.id, "type": r.type, "a": r.a, "b": r.b, "start": r.start, "end": r.end,
                "raw_label": r.raw_label, "weak": weak,
                "confidence": max(ev.confidence for ev in evidence),
                "evidence": [{"doc_id": ev.doc_id, "page": ev.page, "quote": ev.quote,
                              "method": ev.method, "confidence": ev.confidence}
                             for ev in evidence]}

    def _edges(self, rels: list[Relation]) -> list[dict]:
        self._check_docs({ev.doc_id for r in rels for ev in r.evidence})
        self.prefetch({x for r in rels for x in (r.a, r.b)})
        return [e for r in sorted(rels, key=lambda r: r.id) if (e := self._edge(r))]

    def edges_of(self, eid: str) -> list[dict]:
        if self.node(eid) is None:
            return []
        self.prefetch_edges([eid])
        return self._edges(self._rel_cache[eid])

    def prefetch_edges(self, eids) -> None:
        """Load the relations of many entities at once (one round trip per batch)."""
        missing = sorted({e for e in eids if e not in self._rel_cache})
        if missing:
            loaded = self._load_relations_of_many(missing)
            for eid in missing:
                self._rel_cache[eid] = loaded.get(eid, [])
            rels = [r for eid in missing for r in self._rel_cache[eid]]
            self._check_docs({ev.doc_id for r in rels for ev in r.evidence})
            self.prefetch({x for r in rels for x in (r.a, r.b)})

    def nodes(self, types=None, subtypes=None):
        """Visible entities; `subtypes` narrows by the stored subtype ("" for
        none) before the per-document visible subtype is worked out."""
        batch = []
        for eid in self._iter_entity_ids(types, subtypes):
            batch.append(eid)
            if len(batch) >= 1000:
                yield from self._emit(batch, types)
                batch = []
        yield from self._emit(batch, types)

    def _emit(self, batch, types):
        self.prefetch(batch)
        self.prefetch_edges([e for e in batch if self._node_cache[e]])
        for eid in batch:
            n = self._node_cache[eid]
            if n and (types is None or n["type"] in types):
                yield n

    def edges(self, types=None):
        batch = []
        for r in self._iter_relations(types):
            batch.append(r)
            if len(batch) >= 1000:
                yield from self._edges(batch)
                batch = []
        yield from self._edges(batch)

    def document(self, doc_id: str) -> Document | None:
        self._check_docs([doc_id])
        return self._docs.get(doc_id)


class MemoryView(GraphView):
    def __init__(self, store: MemoryGraphStore, scope, include_weak: bool):
        super().__init__(scope, include_weak)
        self.s = store

    def name_candidates(self, words) -> set[str] | None:
        return self.s.entities_with_words(words)

    def _iter_record_docs(self, corpus_ids):
        corpora = set(corpus_ids)
        with self.s._lock:
            return [d for d in self.s.documents.values()
                    if d.kind == RECORD_KIND and d.corpus_id in corpora]

    def _load_record_quotes(self, doc_ids):
        out = {}
        with self.s._lock:
            for doc_id in doc_ids:
                for rid in sorted(self.s._doc_rels.get(doc_id, ())):
                    r = self.s.relations.get(rid)
                    quote = next((ev.quote for ev in (r.evidence if r else ())
                                  if ev.doc_id == doc_id and ev.quote), "")
                    if quote:
                        out[doc_id] = quote
                        break
        return out

    def _load_documents(self, doc_ids):
        return {d: self.s.documents[d] for d in doc_ids if d in self.s.documents}

    def _load_nodes(self, eids):
        out = {}
        for eid in eids:
            e = self.s.entities.get(eid)
            if e is not None:
                out[eid] = (e, [self.s.mentions[m] for m in self.s._mentions_of.get(eid, ())])
        return out

    def _load_relations_of(self, eid):
        return [self.s.relations[r] for r in self.s._rels_of.get(eid, ()) if r in self.s.relations]

    def _iter_entity_ids(self, types=None, subtypes=None):
        return [e.id for e in sorted(self.s.entities.values(), key=lambda e: e.id)
                if (types is None or e.type in types)
                and (subtypes is None or (e.subtype or "") in subtypes)]

    def _iter_relations(self, types=None):
        return [self.s.relations[r] for r in sorted(self.s.relations)
                if types is None or self.s.relations[r].type in types]

    def _load_doc_mentions(self, doc_ids, subtypes):
        out = {}
        for doc_id in doc_ids:
            for mid in self.s._doc_mentions.get(doc_id, ()):
                m = self.s.mentions.get(mid)
                e = self.s.entities.get(m.entity_id) if m is not None else None
                if e is not None and e.subtype in subtypes and e.status != "rejected":
                    out.setdefault(doc_id, []).append((e.subtype, m))
        return out


def evidence_from_dict(raw: dict) -> Evidence:
    return Evidence(raw["doc_id"], raw.get("quote", ""), raw.get("page"),
                    raw.get("method", "llm"), float(raw.get("confidence", 1.0)))


def attribute_from_dict(raw: dict) -> AttributeValue:
    return AttributeValue(raw["name"], str(raw["value"]), raw["doc_id"], raw.get("page"))
