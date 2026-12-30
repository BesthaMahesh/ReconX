"""Deterministic multi-rule reconciliation matching engine.

Matching order (each transaction consumed at most once, same currency & sign):
1. ``reference_exact``: same normalized reference, same signed amount (any date gap).
   Paired globally by ``(date_gap, -description_score)``. Ties go to ``review``.
2. Reference-scoped grouping (``reference_group``) for unmatched items sharing a
   reference, then ``exception_reference_amount_mismatch`` for remaining mismatches.
3. Global ``(currency, amount)`` window pairing using hash buckets + bisect date
   slicing (never O(N^2) all-pairs):
   - 0-day date gap paired globally first by descending description score.
   - Date gap > 0 paired globally by ``(date_gap, -description_score)``; requires
     description similarity >= ``fuzzy_threshold`` AND unique mutual-best candidate
     for both sides. Ties and weak-evidence candidates go to ``review``.
   - Conflicting non-null references always go to ``review``.
4. Unreferenced group matches (1:N and N:1) are NEVER auto-matched; they are
   surfaced in ``review`` as ``group_sum_suggested``.
"""

from __future__ import annotations

import logging
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal
from itertools import combinations

from rapidfuzz import fuzz

from reconx.logging_config import log_event
from reconx.models import MatchingConfig, MatchResult, Transaction
from reconx.normalize import normalize_description


def _sort_key(tx: Transaction) -> tuple[str, int, str]:
    return (tx.date.isoformat(), tx.row_number, tx.transaction_id)


def _date_gap(a: Transaction, b: Transaction) -> int:
    return abs((a.date - b.date).days)


def _has_conflicting_refs(a: Transaction, b: Transaction) -> bool:
    return a.reference is not None and b.reference is not None and a.reference != b.reference


def _sum_amounts(txs: Sequence[Transaction]) -> Decimal:
    return sum((t.amount for t in txs), start=Decimal("0.00"))


def _desc_score(a_norm: str, b_norm: str) -> float:
    if a_norm == b_norm:
        return 100.0
    if not a_norm or not b_norm:
        return 0.0
    return float(fuzz.token_sort_ratio(a_norm, b_norm))


def _make_match(
    rule_used: str,
    bank_txs: Sequence[Transaction],
    ledger_txs: Sequence[Transaction],
    confidence: float,
    reason: str,
) -> MatchResult:
    b_ids = tuple(sorted(t.transaction_id for t in bank_txs))
    l_ids = tuple(sorted(t.transaction_id for t in ledger_txs))
    currency = bank_txs[0].currency if bank_txs else ledger_txs[0].currency
    return MatchResult(
        status="matched",
        rule_used=rule_used,  # type: ignore[arg-type]
        confidence=confidence,
        reason=reason,
        bank_ids=b_ids,
        ledger_ids=l_ids,
        bank_amount=_sum_amounts(bank_txs),
        ledger_amount=_sum_amounts(ledger_txs),
        currency=currency,
    )


def _make_review(
    rule_used: str,
    bank_txs: Sequence[Transaction],
    ledger_txs: Sequence[Transaction],
    reason: str,
) -> MatchResult:
    b_ids = tuple(sorted(t.transaction_id for t in bank_txs))
    l_ids = tuple(sorted(t.transaction_id for t in ledger_txs))
    if bank_txs:
        currency: str | None = bank_txs[0].currency
    elif ledger_txs:
        currency = ledger_txs[0].currency
    else:
        currency = None
    return MatchResult(
        status="review",
        rule_used=rule_used,  # type: ignore[arg-type]
        confidence=0.0,
        reason=reason,
        bank_ids=b_ids,
        ledger_ids=l_ids,
        bank_amount=_sum_amounts(bank_txs) if bank_txs else None,
        ledger_amount=_sum_amounts(ledger_txs) if ledger_txs else None,
        currency=currency,
    )


def _consume(
    used_bank: set[str],
    used_ledger: set[str],
    bank_txs: Sequence[Transaction],
    ledger_txs: Sequence[Transaction],
) -> None:
    for t in bank_txs:
        used_bank.add(t.transaction_id)
    for t in ledger_txs:
        used_ledger.add(t.transaction_id)


def _pair_globally(
    b_items: Sequence[Transaction],
    l_items: Sequence[Transaction],
    *,
    norm_cache: dict[str, str],
    used_bank: set[str],
    used_ledger: set[str],
    max_window_days: int | None,
    min_gap: int,
    date_window_days: int,
    fuzzy_threshold: float,
    require_threshold: bool,
    require_mutual_best: bool,
    rule_override: str | None,
    results: list[MatchResult],
) -> None:
    """Pair bank and ledger items globally by ``(date_gap, -description_score)``.

    Never breaks ties by row order: any tied best candidates are sent to Review.
    Uses date-ordinal binary search when ``max_window_days`` is bounded so
    candidate generation does not compare all bank rows against all ledger rows.
    """
    active_b = [t for t in b_items if t.transaction_id not in used_bank]
    active_l = [t for t in l_items if t.transaction_id not in used_ledger]
    if not active_b or not active_l:
        return

    l_sorted = sorted(active_l, key=lambda t: (t.date.toordinal(), t.transaction_id))
    l_ordinals = [t.date.toordinal() for t in l_sorted]
    b_map = {t.transaction_id: t for t in active_b}
    l_map = {t.transaction_id: t for t in l_sorted}

    # Build candidate edge list using bisect slicing when windowed.
    # Store (gap, -score, b_id, l_id).
    edges: list[tuple[int, float, str, str]] = []
    for bt in active_b:
        b_ord = bt.date.toordinal()
        if max_window_days is None:
            lo, hi = 0, len(l_sorted)
        else:
            lo = bisect_left(l_ordinals, b_ord - max_window_days)
            hi = bisect_right(l_ordinals, b_ord + max_window_days)
        if lo >= hi:
            continue
        b_norm = norm_cache[bt.transaction_id]
        for lt in l_sorted[lo:hi]:
            gap = abs(b_ord - lt.date.toordinal())
            if gap < min_gap:
                continue
            score = _desc_score(b_norm, norm_cache[lt.transaction_id])
            edges.append((gap, -score, bt.transaction_id, lt.transaction_id))

    if not edges:
        return

    # Sort purely by (date_gap, -score) — NEVER by row order.
    edges.sort(key=lambda e: (e[0], e[1]))

    # Index active best-key per bank and ledger item for O(1) mutual-best & tie checks.
    while True:
        best_for_b: dict[str, tuple[int, float]] = {}
        best_for_l: dict[str, tuple[int, float]] = {}
        b_best_partners: dict[str, set[str]] = defaultdict(set)
        l_best_partners: dict[str, set[str]] = defaultdict(set)

        live_edges: list[tuple[int, float, str, str]] = []
        for e in edges:
            gap, neg_score, bid, lid = e
            if bid in used_bank or lid in used_ledger:
                continue
            live_edges.append(e)
            rank = (gap, neg_score)
            cur_b = best_for_b.get(bid)
            if cur_b is None or rank < cur_b:
                best_for_b[bid] = rank
                b_best_partners[bid] = {lid}
            elif rank == cur_b:
                b_best_partners[bid].add(lid)

            cur_l = best_for_l.get(lid)
            if cur_l is None or rank < cur_l:
                best_for_l[lid] = rank
                l_best_partners[lid] = {bid}
            elif rank == cur_l:
                l_best_partners[lid].add(bid)

        if not live_edges:
            break

        edges = live_edges
        progressed = False

        # Handle unique mutual-best pairs first (no ties on either side).
        for gap, neg_score, bid, lid in edges:
            if bid in used_bank or lid in used_ledger:
                continue
            score = -neg_score
            rank = (gap, neg_score)
            if best_for_b[bid] != rank or best_for_l[lid] != rank:
                continue
            b_partners = b_best_partners[bid]
            l_partners = l_best_partners[lid]
            if len(b_partners) != 1 or len(l_partners) != 1:
                continue

            bt = b_map[bid]
            lt = l_map[lid]
            if _has_conflicting_refs(bt, lt):
                _consume(used_bank, used_ledger, [bt], [lt])
                results.append(
                    _make_review(
                        "exception_reference_conflict",
                        [bt],
                        [lt],
                        f"conflicting references ({bt.reference} vs {lt.reference})",
                    )
                )
                progressed = True
                continue

            if require_threshold and score < fuzzy_threshold:
                _consume(used_bank, used_ledger, [bt], [lt])
                results.append(
                    _make_review(
                        "exception_weak_evidence",
                        [bt],
                        [lt],
                        f"date gap {gap}d with description score {score:.1f} < {fuzzy_threshold}",
                    )
                )
                progressed = True
                continue

            if rule_override is not None:
                rule_used = rule_override
                conf = 1.0 if gap == 0 else 0.98
                reason = (
                    f"exact reference {bt.reference} and signed amount {bt.amount} "
                    f"(date gap {gap}d)"
                )
            elif gap <= date_window_days:
                rule_used = "amount_date_window"
                conf = round(0.95 - (gap / max(date_window_days + 1, 1)) * 0.10, 4)
                reason = f"same amount {bt.amount}, gap {gap}d, score {score:.1f}"
            else:
                rule_used = "amount_fuzzy_desc"
                conf = round(score / 100.0 * 0.90, 4)
                reason = f"same amount, fuzzy score {score:.1f}, gap {gap}d"

            _consume(used_bank, used_ledger, [bt], [lt])
            results.append(_make_match(rule_used, [bt], [lt], confidence=conf, reason=reason))
            progressed = True

        if progressed:
            continue

        # No unique mutual-best pair remains; route tied or non-mutual candidates to Review.
        for gap, neg_score, bid, lid in edges:
            if bid in used_bank or lid in used_ledger:
                continue
            rank = (gap, neg_score)
            if best_for_b[bid] == rank and len(b_best_partners[bid]) > 1:
                tied_l = [l_map[x] for x in sorted(b_best_partners[bid]) if x not in used_ledger]
                if tied_l:
                    bt = b_map[bid]
                    _consume(used_bank, used_ledger, [bt], tied_l)
                    results.append(
                        _make_review(
                            "exception_ambiguous_tie",
                            [bt],
                            tied_l,
                            f"tied candidates at gap {gap}d and score {-neg_score:.1f}",
                        )
                    )
                    progressed = True
            elif best_for_l[lid] == rank and len(l_best_partners[lid]) > 1:
                tied_b = [b_map[x] for x in sorted(l_best_partners[lid]) if x not in used_bank]
                if tied_b:
                    lt = l_map[lid]
                    _consume(used_bank, used_ledger, tied_b, [lt])
                    results.append(
                        _make_review(
                            "exception_ambiguous_tie",
                            tied_b,
                            [lt],
                            f"tied candidates at gap {gap}d and score {-neg_score:.1f}",
                        )
                    )
                    progressed = True

        if progressed:
            continue

        if require_mutual_best:
            # Remaining live edges lack a mutual-best pair -> Review.
            for gap, neg_score, bid, lid in edges:
                if bid in used_bank or lid in used_ledger:
                    continue
                bt = b_map[bid]
                lt = l_map[lid]
                _consume(used_bank, used_ledger, [bt], [lt])
                results.append(
                    _make_review(
                        "exception_ambiguous_tie",
                        [bt],
                        [lt],
                        f"non-mutual candidate at gap {gap}d and score {-neg_score:.1f}",
                    )
                )
        break


def _rule_reference_exact(
    bank_txs: Sequence[Transaction],
    ledger_txs: Sequence[Transaction],
    norm_cache: dict[str, str],
    used_bank: set[str],
    used_ledger: set[str],
    config: MatchingConfig,
    results: list[MatchResult],
) -> None:
    """Rule 1: same normalized reference, same currency, same signed amount (any date gap)."""
    ledger_by_key: dict[tuple[str, str, Decimal], list[Transaction]] = defaultdict(list)
    for lt in ledger_txs:
        if lt.transaction_id not in used_ledger and lt.reference is not None:
            ledger_by_key[(lt.currency, lt.reference, lt.amount)].append(lt)

    bank_by_key: dict[tuple[str, str, Decimal], list[Transaction]] = defaultdict(list)
    for bt in bank_txs:
        if bt.transaction_id not in used_bank and bt.reference is not None:
            bank_by_key[(bt.currency, bt.reference, bt.amount)].append(bt)

    for key in sorted(set(bank_by_key) & set(ledger_by_key)):
        _pair_globally(
            bank_by_key[key],
            ledger_by_key[key],
            norm_cache=norm_cache,
            used_bank=used_bank,
            used_ledger=used_ledger,
            max_window_days=None,
            min_gap=0,
            date_window_days=config.date_window_days,
            fuzzy_threshold=config.fuzzy_threshold,
            require_threshold=False,
            require_mutual_best=True,
            rule_override="reference_exact",
            results=results,
        )


def _find_subset_matches(
    anchor: Transaction,
    candidates: Sequence[Transaction],
    max_group_size: int,
) -> list[tuple[Transaction, ...]]:
    """Return all subsets of size 2..max_group_size summing to anchor.amount."""
    target = anchor.amount
    found: list[tuple[Transaction, ...]] = []
    upper = min(max_group_size, len(candidates))
    for size in range(2, upper + 1):
        for combo in combinations(candidates, size):
            if _sum_amounts(combo) == target:
                found.append(combo)
    return found


def _rule_reference_group_and_mismatch(
    bank_txs: Sequence[Transaction],
    ledger_txs: Sequence[Transaction],
    used_bank: set[str],
    used_ledger: set[str],
    max_group_size: int,
    results: list[MatchResult],
) -> None:
    """Group unmatched split payments sharing a reference; flag remaining mismatches."""
    bank_by_ref: dict[tuple[str, int, str], list[Transaction]] = defaultdict(list)
    ledger_by_ref: dict[tuple[str, int, str], list[Transaction]] = defaultdict(list)

    for bt in bank_txs:
        if bt.transaction_id not in used_bank and bt.reference is not None:
            bank_by_ref[(bt.currency, bt.sign, bt.reference)].append(bt)
    for lt in ledger_txs:
        if lt.transaction_id not in used_ledger and lt.reference is not None:
            ledger_by_ref[(lt.currency, lt.sign, lt.reference)].append(lt)

    for key in sorted(set(bank_by_ref) & set(ledger_by_ref)):
        b_list = sorted(bank_by_ref[key], key=_sort_key)
        l_list = sorted(ledger_by_ref[key], key=_sort_key)

        for bt in b_list:
            if bt.transaction_id in used_bank:
                continue
            avail_l = [lt for lt in l_list if lt.transaction_id not in used_ledger]
            if len(avail_l) < 2:
                break
            combos = _find_subset_matches(bt, avail_l, max_group_size)
            if len(combos) == 1:
                combo = combos[0]
                _consume(used_bank, used_ledger, [bt], combo)
                results.append(
                    _make_match(
                        "reference_group",
                        [bt],
                        combo,
                        confidence=0.95,
                        reason=f"split payment group (1:{len(combo)}) sharing reference {key[2]}",
                    )
                )
            elif len(combos) > 1:
                _consume(used_bank, used_ledger, [bt], avail_l)
                results.append(
                    _make_review(
                        "exception_ambiguous_tie",
                        [bt],
                        avail_l,
                        f"ambiguous split payment groups for reference {key[2]}",
                    )
                )

        for lt in l_list:
            if lt.transaction_id in used_ledger:
                continue
            avail_b = [bt for bt in b_list if bt.transaction_id not in used_bank]
            if len(avail_b) < 2:
                break
            combos = _find_subset_matches(lt, avail_b, max_group_size)
            if len(combos) == 1:
                combo = combos[0]
                _consume(used_bank, used_ledger, combo, [lt])
                results.append(
                    _make_match(
                        "reference_group",
                        combo,
                        [lt],
                        confidence=0.95,
                        reason=f"split payment group ({len(combo)}:1) sharing reference {key[2]}",
                    )
                )
            elif len(combos) > 1:
                _consume(used_bank, used_ledger, avail_b, [lt])
                results.append(
                    _make_review(
                        "exception_ambiguous_tie",
                        avail_b,
                        [lt],
                        f"ambiguous split payment groups for reference {key[2]}",
                    )
                )

        rem_b = [bt for bt in b_list if bt.transaction_id not in used_bank]
        rem_l = [lt for lt in l_list if lt.transaction_id not in used_ledger]
        if rem_b and rem_l:
            _consume(used_bank, used_ledger, rem_b, rem_l)
            results.append(
                _make_review(
                    "exception_reference_amount_mismatch",
                    rem_b,
                    rem_l,
                    f"same reference {key[2]} with differing amounts",
                )
            )


def _rule_amount_and_fuzzy_global(
    bank_txs: Sequence[Transaction],
    ledger_txs: Sequence[Transaction],
    norm_cache: dict[str, str],
    used_bank: set[str],
    used_ledger: set[str],
    config: MatchingConfig,
    results: list[MatchResult],
) -> None:
    """Rule 2 & 3: hash-bucketed global pairing, 0-day first then gap > 0."""
    bank_by_key: dict[tuple[str, Decimal], list[Transaction]] = defaultdict(list)
    ledger_by_key: dict[tuple[str, Decimal], list[Transaction]] = defaultdict(list)

    for bt in bank_txs:
        if bt.transaction_id not in used_bank:
            bank_by_key[(bt.currency, bt.amount)].append(bt)
    for lt in ledger_txs:
        if lt.transaction_id not in used_ledger:
            ledger_by_key[(lt.currency, lt.amount)].append(lt)

    shared_keys = sorted(set(bank_by_key) & set(ledger_by_key))
    max_window = max(config.date_window_days, config.fuzzy_window_days)

    for key in shared_keys:
        b_list = bank_by_key[key]
        l_list = ledger_by_key[key]

        # Pass A: 0-day gap first (global, descending description score).
        _pair_globally(
            b_list,
            l_list,
            norm_cache=norm_cache,
            used_bank=used_bank,
            used_ledger=used_ledger,
            max_window_days=0,
            min_gap=0,
            date_window_days=config.date_window_days,
            fuzzy_threshold=config.fuzzy_threshold,
            require_threshold=False,
            require_mutual_best=True,
            rule_override=None,
            results=results,
        )

        # Pass B: date gap > 0 (global by (gap, -score), require threshold + mutual best).
        _pair_globally(
            b_list,
            l_list,
            norm_cache=norm_cache,
            used_bank=used_bank,
            used_ledger=used_ledger,
            max_window_days=max_window,
            min_gap=1,
            date_window_days=config.date_window_days,
            fuzzy_threshold=config.fuzzy_threshold,
            require_threshold=True,
            require_mutual_best=True,
            rule_override=None,
            results=results,
        )


def _suggest_groups_side(
    anchors: Sequence[Transaction],
    parts_pool: Sequence[Transaction],
    *,
    anchor_is_bank: bool,
    used_bank: set[str],
    used_ledger: set[str],
    window_days: int,
    max_group_size: int,
    results: list[MatchResult],
) -> None:
    """Surface unreferenced 1:N / N:1 group matches in Review (never auto-match)."""
    by_bucket: dict[tuple[str, int], list[Transaction]] = defaultdict(list)
    for p in parts_pool:
        by_bucket[(p.currency, p.sign)].append(p)

    bucket_sorted: dict[tuple[str, int], tuple[list[int], list[Transaction]]] = {}
    for bucket, items in by_bucket.items():
        ordered = sorted(items, key=lambda t: (t.date.toordinal(), t.transaction_id))
        bucket_sorted[bucket] = ([t.date.toordinal() for t in ordered], ordered)

    for anchor in sorted(anchors, key=_sort_key):
        anchor_used = used_bank if anchor_is_bank else used_ledger
        if anchor.transaction_id in anchor_used:
            continue
        bucket = (anchor.currency, anchor.sign)
        if bucket not in bucket_sorted:
            continue

        ordinals, ordered = bucket_sorted[bucket]
        a_ord = anchor.date.toordinal()
        lo = bisect_left(ordinals, a_ord - window_days)
        hi = bisect_right(ordinals, a_ord + window_days)

        part_used = used_ledger if anchor_is_bank else used_bank
        candidates = [
            p
            for p in ordered[lo:hi]
            if p.transaction_id not in part_used and abs(p.amount) < abs(anchor.amount)
        ]
        if len(candidates) < 2:
            continue
        if len(candidates) > 12:
            candidates = sorted(candidates, key=lambda p: _date_gap(anchor, p))[:12]

        combos = _find_subset_matches(anchor, candidates, max_group_size)
        if not combos:
            continue

        # Pick closest combination(s) by total date gap and show in Review as suggestion.
        scored = sorted(
            ((sum(_date_gap(anchor, p) for p in c), c) for c in combos),
            key=lambda x: x[0],
        )
        best_gap = scored[0][0]
        best_combos = [c for g, c in scored if g == best_gap]
        if len(best_combos) == 1:
            suggested = list(best_combos[0])
            reason = f"suggested unreferenced group sum (total gap {best_gap}d)"
        else:
            suggested = list({p.transaction_id: p for c in best_combos for p in c}.values())
            reason = f"multiple suggested unreferenced group sums tied at {best_gap}d gap"

        if anchor_is_bank:
            _consume(used_bank, used_ledger, [anchor], suggested)
            results.append(_make_review("group_sum_suggested", [anchor], suggested, reason))
        else:
            _consume(used_bank, used_ledger, suggested, [anchor])
            results.append(_make_review("group_sum_suggested", suggested, [anchor], reason))


def _rule_group_sum_review(
    bank_txs: Sequence[Transaction],
    ledger_txs: Sequence[Transaction],
    used_bank: set[str],
    used_ledger: set[str],
    window_days: int,
    max_group_size: int,
    results: list[MatchResult],
) -> None:
    """Rule 4: suggest unreferenced group matches in Review only (never auto-match)."""
    unmatched_b = [bt for bt in bank_txs if bt.transaction_id not in used_bank]
    unmatched_l = [lt for lt in ledger_txs if lt.transaction_id not in used_ledger]
    _suggest_groups_side(
        unmatched_b,
        unmatched_l,
        anchor_is_bank=True,
        used_bank=used_bank,
        used_ledger=used_ledger,
        window_days=window_days,
        max_group_size=max_group_size,
        results=results,
    )
    unmatched_b = [bt for bt in bank_txs if bt.transaction_id not in used_bank]
    unmatched_l = [lt for lt in ledger_txs if lt.transaction_id not in used_ledger]
    _suggest_groups_side(
        unmatched_l,
        unmatched_b,
        anchor_is_bank=False,
        used_bank=used_bank,
        used_ledger=used_ledger,
        window_days=window_days,
        max_group_size=max_group_size,
        results=results,
    )


def match_transactions(
    bank_transactions: Sequence[Transaction],
    ledger_transactions: Sequence[Transaction],
    config: MatchingConfig,
    *,
    logger: logging.Logger | None = None,
) -> list[MatchResult]:
    """Run the deterministic matching pipeline and return canonically sorted results."""
    used_bank: set[str] = set()
    used_ledger: set[str] = set()
    results: list[MatchResult] = []

    bank_sorted = sorted(bank_transactions, key=_sort_key)
    ledger_sorted = sorted(ledger_transactions, key=_sort_key)

    norm_cache: dict[str, str] = {
        t.transaction_id: normalize_description(t.description)
        for t in (*bank_sorted, *ledger_sorted)
    }

    _rule_reference_exact(
        bank_sorted, ledger_sorted, norm_cache, used_bank, used_ledger, config, results
    )
    _rule_reference_group_and_mismatch(
        bank_sorted, ledger_sorted, used_bank, used_ledger, config.max_group_size, results
    )
    _rule_amount_and_fuzzy_global(
        bank_sorted, ledger_sorted, norm_cache, used_bank, used_ledger, config, results
    )
    _rule_group_sum_review(
        bank_sorted,
        ledger_sorted,
        used_bank,
        used_ledger,
        config.group_window_days,
        config.max_group_size,
        results,
    )

    for bt in bank_sorted:
        if bt.transaction_id not in used_bank:
            results.append(
                MatchResult(
                    status="bank_only",
                    rule_used="unmatched",
                    confidence=0.0,
                    reason="no matching ledger transaction found",
                    bank_ids=(bt.transaction_id,),
                    ledger_ids=(),
                    bank_amount=bt.amount,
                    ledger_amount=None,
                    currency=bt.currency,
                )
            )
    for lt in ledger_sorted:
        if lt.transaction_id not in used_ledger:
            results.append(
                MatchResult(
                    status="ledger_only",
                    rule_used="unmatched",
                    confidence=0.0,
                    reason="no matching bank transaction found",
                    bank_ids=(),
                    ledger_ids=(lt.transaction_id,),
                    bank_amount=None,
                    ledger_amount=lt.amount,
                    currency=lt.currency,
                )
            )

    results.sort(key=lambda r: (r.status, r.rule_used, r.bank_ids, r.ledger_ids))

    if logger is not None:
        log_event(
            logger,
            "matching complete",
            bank_count=len(bank_sorted),
            ledger_count=len(ledger_sorted),
            matched_count=sum(1 for r in results if r.status == "matched"),
            bank_only_count=sum(1 for r in results if r.status == "bank_only"),
            ledger_only_count=sum(1 for r in results if r.status == "ledger_only"),
            review_count=sum(1 for r in results if r.status == "review"),
        )
    return results
