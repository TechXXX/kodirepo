"""Standalone subtitle selector focused only on subtitle/source alignment.

This first version intentionally keeps the policy small and deterministic:

- direct subtitle filename evidence is preferred over comments
- comments remain secondary, except when they clearly upgrade the same subtitle item
  to a stronger release alias for the source being evaluated
- AI or machine-translated subtitles are demoted, but still remain candidates
- when no direct release match exists, strong shared structure can still score as fallback
- playback or stream resolution concerns are out of scope for this module

The selector accepts lightweight source/subtitle dictionaries so it can be
integrated into a larger pipeline before the surrounding models are finalized.
"""

from __future__ import annotations

import os
import re
from typing import Any

COMMON_TOKENS = {
    "1080p",
    "2160p",
    "720p",
    "480p",
    "web",
    "webrip",
    "webdl",
    "web-dl",
    "bluray",
    "brrip",
    "bdrip",
    "hdrip",
    "x264",
    "x265",
    "h264",
    "h265",
    "hevc",
    "aac",
    "ddp",
    "dts",
    "proper",
    "repack",
    "extended",
    "limited",
    "multi",
    "subs",
    "sub",
}

AI_HINTS = (
    "ai",
    "machine translated",
    "machine-translated",
    "machine translation",
    "translated by ai",
    "auto translated",
    "auto-translated",
)

KNOWN_EXTENSIONS = {
    ".srt",
    ".sub",
    ".ass",
    ".ssa",
    ".vtt",
    ".mkv",
    ".mp4",
    ".avi",
    ".m2ts",
    ".ts",
}
SUPERSCRIPT_FOOTNOTE_PATTERN = re.compile("[\u00b9\u00b2\u00b3\u2070-\u2079]+")

QUALITY_RANKS = {
    "2160p": 4,
    "4k": 4,
    "1080p": 3,
    "720p": 2,
    "480p": 1,
    "sd": 1,
}

BRACKET_TECH_TOKENS = {
    "2160p",
    "1080p",
    "720p",
    "480p",
    "4k",
    "web",
    "webrip",
    "webdl",
    "bluray",
    "bdrip",
    "brrip",
    "hdrip",
    "dvdrip",
    "remux",
    "x264",
    "x265",
    "h264",
    "h265",
    "hevc",
    "aac",
    "ddp",
    "dts",
    "ac3",
    "flac",
    "truehd",
    "atmos",
}

RELEASE_FAMILY_MAP = {
    "webrip": "web",
    "webdl": "web",
    "web": "web",
    "dvdrip": "disc",
    "bluray": "disc",
    "bdrip": "disc",
    "brrip": "disc",
    "hdrip": "disc",
    "telesync": "prerelease",
    "cam": "prerelease",
    "telecine": "prerelease",
    "screener": "prerelease",
}

PRERELEASE_TYPES = {
    "telesync",
    "cam",
    "telecine",
    "screener",
}

AI_TRANSLATION_PENALTY = 20
PRERELEASE_PENALTY = 20
COMMENT_FALLBACK_MAX_SCORE = 79
COMMENT_ALIAS_UPGRADE_REASONS = {
    "exact_normalized_match",
    "release_group_and_token_overlap",
}
GENERIC_TITLE_ONLY_FALLBACK_SCORE = 25
LOW_INFORMATION_SOURCE_CONTAINMENT_SCORE = 40


def rank_sources_by_subtitle_match(
    sources: list[dict[str, Any]],
    subtitles: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return sources ranked by how well they align with available subtitles."""

    ranked: list[dict[str, Any]] = []
    prepared_subtitles = [_prepare_subtitle(subtitle) for subtitle in subtitles]

    for index, source in enumerate(sources):
        prepared_source = _prepare_release_text(_source_release_name(source))
        source_quality_rank = _source_quality_rank(source, prepared_source)
        source_size = _source_size_value(source)
        best_match = _best_match_for_release(prepared_source, prepared_subtitles)
        # A scraper can list a torrent by a short name while the video inside carries the
        # full release name (Apt.Pupil.1998.1080p.BluRay holds ...x264.AAC-[YTS.MX].mp4).
        # Score that name too and keep whichever matches a subtitle better.
        for alternate_name in source.get("alternate_release_names") or []:
            prepared_alternate = _prepare_release_text(str(alternate_name))
            if not prepared_alternate["normalized"]:
                continue
            alternate_match = _best_match_for_release(prepared_alternate, prepared_subtitles)
            if alternate_match["score"] > best_match["score"]:
                prepared_source, best_match = prepared_alternate, alternate_match

        ranked.append(
            {
                "source": source,
                "score": best_match["score"],
                "matched_subtitle": best_match["subtitle"],
                "match_reason": best_match["reason"],
                "used_comments_fallback": best_match["used_comments_fallback"],
                "debug": {
                    "source_release_name": prepared_source["raw"],
                    "source_normalized": prepared_source["normalized"],
                    "source_release_group": prepared_source["release_group"],
                    "subtitle_release_name": best_match["subtitle_release_name"],
                    "subtitle_release_group": best_match["subtitle_release_group"],
                    "token_overlap": best_match["token_overlap"],
                    "ai_penalty_applied": best_match["ai_penalty_applied"],
                    "prerelease_penalty_applied": best_match["prerelease_penalty_applied"],
                    "comment_candidate_count": best_match["comment_candidate_count"],
                    "source_quality_rank": source_quality_rank,
                    "source_size": source_size,
                    "source_type": prepared_source["source_type"],
                    "source_is_prerelease": prepared_source["is_prerelease"],
                    "subtitle_type": best_match["subtitle_source_type"],
                    "subtitle_is_prerelease": best_match["subtitle_is_prerelease"],
                },
                "_source_quality_rank": source_quality_rank,
                "_source_size": source_size,
                "_token_overlap": best_match["token_overlap"],
                "_matched_subtitle_is_translated": best_match["matched_subtitle_is_translated"],
                "_source_is_prerelease": prepared_source["is_prerelease"],
                "_subtitle_is_prerelease": best_match["subtitle_is_prerelease"],
                "_sort_index": index,
            }
        )

    ranked.sort(
        key=lambda item: (
            item["_matched_subtitle_is_translated"],
            item["_source_is_prerelease"] or item["_subtitle_is_prerelease"],
            -item["score"],
            -item["_source_quality_rank"],
            -item["_token_overlap"],
            -item["_source_size"],
            item["_sort_index"],
        )
    )
    for item in ranked:
        item.pop("_source_quality_rank", None)
        item.pop("_source_size", None)
        item.pop("_token_overlap", None)
        item.pop("_matched_subtitle_is_translated", None)
        item.pop("_source_is_prerelease", None)
        item.pop("_subtitle_is_prerelease", None)
        item.pop("_sort_index", None)
    return ranked


def _best_match_for_release(
    prepared_source: dict[str, Any],
    prepared_subtitles: list[dict[str, Any]],
) -> dict[str, Any]:
    """Direct subtitle names first; comments only when no direct name matches."""
    best_direct = _best_match_for_source(prepared_source, prepared_subtitles, allow_comments=False)
    if best_direct["score"] != 0:
        return best_direct
    return _best_match_for_source(prepared_source, prepared_subtitles, allow_comments=True)


def _best_match_for_source(
    prepared_source: dict[str, Any],
    prepared_subtitles: list[dict[str, Any]],
    *,
    allow_comments: bool,
) -> dict[str, Any]:
    best = _empty_match()

    for subtitle_index, prepared_subtitle in enumerate(prepared_subtitles):
        direct_candidate = prepared_subtitle["direct_release"]
        subtitle_best = _empty_match()
        direct_result = _empty_match()

        if direct_candidate is not None:
            direct_result = _evaluate_subtitle_candidate(
                prepared_source,
                prepared_subtitle,
                direct_candidate,
                subtitle_index,
                cap_comment_score=False,
                used_comments_fallback=False,
            )
            direct_result = _demote_bare_generic_containment_match(
                direct_result,
                direct_candidate,
            )
            direct_result = _demote_low_information_source_containment_match(
                direct_result,
                prepared_source,
                direct_candidate,
            )
            subtitle_best = _choose_better_match(subtitle_best, direct_result)

        if direct_result["score"] > 0:
            for comment_candidate in prepared_subtitle["comment_releases"]:
                comment_result = _evaluate_subtitle_candidate(
                    prepared_source,
                    prepared_subtitle,
                    comment_candidate,
                    subtitle_index,
                    cap_comment_score=False,
                    used_comments_fallback=True,
                )
                if not _should_promote_comment_alias(
                    prepared_source,
                    direct_candidate,
                    direct_result,
                    comment_candidate,
                    comment_result,
                ):
                    continue
                subtitle_best = _choose_better_match(subtitle_best, comment_result)
        elif allow_comments:
            for comment_candidate in prepared_subtitle["comment_releases"]:
                comment_result = _evaluate_subtitle_candidate(
                    prepared_source,
                    prepared_subtitle,
                    comment_candidate,
                    subtitle_index,
                    cap_comment_score=True,
                    used_comments_fallback=True,
                )
                subtitle_best = _choose_better_match(subtitle_best, comment_result)

        best = _choose_better_match(best, subtitle_best)

    return best


def _evaluate_subtitle_candidate(
    prepared_source: dict[str, Any],
    prepared_subtitle: dict[str, Any],
    candidate: dict[str, Any],
    subtitle_index: int,
    *,
    cap_comment_score: bool,
    used_comments_fallback: bool,
) -> dict[str, Any]:
    result = _score_candidate_match(prepared_source, candidate)
    if result["score"] == 0:
        return _empty_match()

    if cap_comment_score:
        result["score"] = min(result["score"], COMMENT_FALLBACK_MAX_SCORE)

    ai_penalty_applied = 0
    if prepared_subtitle["is_ai_generated"]:
        ai_penalty_applied = AI_TRANSLATION_PENALTY
        result["score"] = max(0, result["score"] - ai_penalty_applied)

    prerelease_penalty_applied = 0
    if prepared_source["is_prerelease"] or candidate["is_prerelease"]:
        prerelease_penalty_applied = PRERELEASE_PENALTY
        result["score"] = max(0, result["score"] - prerelease_penalty_applied)

    result.update(
        {
            "subtitle": prepared_subtitle["original"],
            "subtitle_release_name": candidate["raw"],
            "subtitle_release_group": candidate["release_group"],
            "subtitle_source_type": candidate["source_type"],
            "subtitle_is_prerelease": candidate["is_prerelease"],
            "used_comments_fallback": used_comments_fallback,
            "ai_penalty_applied": ai_penalty_applied,
            "prerelease_penalty_applied": prerelease_penalty_applied,
            "comment_candidate_count": len(prepared_subtitle["comment_releases"]),
            "matched_subtitle_is_translated": prepared_subtitle["is_ai_generated"],
            "_subtitle_index": subtitle_index,
        }
    )
    return result


def _should_promote_comment_alias(
    prepared_source: dict[str, Any],
    direct_candidate: dict[str, Any] | None,
    direct_result: dict[str, Any],
    comment_candidate: dict[str, Any],
    comment_result: dict[str, Any],
) -> bool:
    if direct_result["score"] <= 0 or comment_result["score"] <= direct_result["score"]:
        return False

    if comment_result["reason"] not in COMMENT_ALIAS_UPGRADE_REASONS:
        return False

    source_quality_rank = prepared_source["quality_rank"]
    if not source_quality_rank:
        return False

    if comment_candidate["quality_rank"] != source_quality_rank:
        return False

    direct_quality_rank = direct_candidate["quality_rank"] if direct_candidate is not None else 0
    if direct_quality_rank == source_quality_rank:
        return False

    return True


def _score_candidate_match(
    prepared_source: dict[str, Any],
    prepared_subtitle_release: dict[str, Any],
) -> dict[str, Any]:
    source_normalized = prepared_source["normalized"]
    subtitle_normalized = prepared_subtitle_release["normalized"]
    source_group = prepared_source["release_group"]
    subtitle_group = prepared_subtitle_release["release_group"]
    source_type = prepared_source["source_type"]
    subtitle_type = prepared_subtitle_release["source_type"]
    source_family = prepared_source["release_family"]
    subtitle_family = prepared_subtitle_release["release_family"]

    token_overlap = len(prepared_source["meaningful_tokens"] & prepared_subtitle_release["meaningful_tokens"])
    same_group = bool(source_group and subtitle_group and source_group == subtitle_group)
    alias_group = bool(
        not same_group
        and _is_release_group_alias(source_group, subtitle_group)
        and _has_matching_episode_marker(source_normalized, subtitle_normalized)
    )
    same_quality = bool(
        prepared_source["quality_rank"]
        and prepared_subtitle_release["quality_rank"]
        and prepared_source["quality_rank"] == prepared_subtitle_release["quality_rank"]
    )
    same_source_type = bool(source_type and subtitle_type and source_type == subtitle_type)
    same_source_family = bool(source_family and subtitle_family and source_family == subtitle_family)
    stable_release_family = source_family in {"web", "disc"} and subtitle_family in {"web", "disc"}
    source_is_episodic = _has_episode_marker(source_normalized)
    has_episode_identity = (
        not source_is_episodic
        or _has_title_identity_overlap(prepared_source, prepared_subtitle_release)
        or (same_group and _has_matching_episode_marker(source_normalized, subtitle_normalized))
    )

    if source_normalized and source_normalized == subtitle_normalized:
        return {
            "score": 100,
            "reason": "exact_normalized_match",
            "token_overlap": token_overlap,
        }

    if same_group and token_overlap >= 2 and has_episode_identity:
        return {
            "score": 90,
            "reason": "release_group_and_token_overlap",
            "token_overlap": token_overlap,
        }

    if alias_group and same_quality and token_overlap >= 2 and has_episode_identity:
        return {
            "score": 85,
            "reason": "release_group_alias_and_token_overlap",
            "token_overlap": token_overlap,
        }

    if stable_release_family and same_source_type and same_quality and token_overlap >= 4 and has_episode_identity:
        return {
            "score": 82,
            "reason": "source_type_and_quality_overlap",
            "token_overlap": token_overlap,
        }

    if (
        stable_release_family
        and same_quality
        and token_overlap >= 2
        and has_episode_identity
        and not (source_group and subtitle_group and source_group != subtitle_group)
    ):
        return {
            "score": 68,
            "reason": "source_family_and_quality_title_overlap",
            "token_overlap": token_overlap,
        }

    if _is_containment_match(source_normalized, subtitle_normalized) and has_episode_identity:
        return {
            "score": 80,
            "reason": "containment_match",
            "token_overlap": token_overlap,
        }

    if stable_release_family and same_source_type and token_overlap >= 4 and has_episode_identity:
        return {
            "score": 70,
            "reason": "source_type_and_token_overlap",
            "token_overlap": token_overlap,
        }

    if same_source_family and same_quality and token_overlap >= 4 and has_episode_identity:
        return {
            "score": 65,
            "reason": "source_family_and_quality_overlap",
            "token_overlap": token_overlap,
        }

    if same_group and has_episode_identity:
        return {
            "score": 60,
            "reason": "release_group_match",
            "token_overlap": token_overlap,
        }

    if token_overlap >= 4 and has_episode_identity:
        return {
            "score": 45,
            "reason": "strong_token_overlap_fallback",
            "token_overlap": token_overlap,
        }

    return {
        "score": 0,
        "reason": "no_useful_match",
        "token_overlap": token_overlap,
    }


def _is_release_group_alias(left: str | None, right: str | None) -> bool:
    """True when one group name is an in-order abbreviation of the other (NGP / NOGRP)."""
    if not left or not right or left == right:
        return False
    short, long_ = sorted((left, right), key=len)
    if len(short) < 3 or short[0] != long_[0] or len(long_) > 2 * len(short):
        return False
    remaining = iter(long_)
    return all(char in remaining for char in short)


def _choose_better_match(current_best: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    if candidate["score"] > current_best["score"]:
        return candidate
    if candidate["score"] < current_best["score"]:
        return current_best

    current_comment = current_best.get("used_comments_fallback", False)
    candidate_comment = candidate.get("used_comments_fallback", False)
    if current_comment != candidate_comment:
        return current_best if not current_comment else candidate

    current_penalty = current_best.get("ai_penalty_applied", 0)
    candidate_penalty = candidate.get("ai_penalty_applied", 0)
    if candidate_penalty != current_penalty:
        return candidate if candidate_penalty < current_penalty else current_best

    current_overlap = current_best.get("token_overlap", 0)
    candidate_overlap = candidate.get("token_overlap", 0)
    if candidate_overlap != current_overlap:
        return candidate if candidate_overlap > current_overlap else current_best

    return candidate if candidate.get("_subtitle_index", 0) < current_best.get("_subtitle_index", 0) else current_best


def _demote_bare_generic_containment_match(
    result: dict[str, Any],
    candidate: dict[str, Any],
) -> dict[str, Any]:
    # An exact match on a bare title is no release identity either: a file inside the
    # torrent named "Apt Pupil (1998).mkv" equals the subtitle "Apt Pupil (1998)".
    if result["reason"] not in ("containment_match", "exact_normalized_match") or result["score"] <= 0:
        return result

    if not _is_bare_generic_subtitle_candidate(candidate):
        return result

    adjusted = dict(result)
    adjusted["score"] = GENERIC_TITLE_ONLY_FALLBACK_SCORE
    adjusted["reason"] = "generic_title_only_fallback"
    return adjusted


def _demote_low_information_source_containment_match(
    result: dict[str, Any],
    prepared_source: dict[str, Any],
    candidate: dict[str, Any],
) -> dict[str, Any]:
    if result["reason"] != "containment_match" or result["score"] <= 0:
        return result

    if not _is_low_information_source(prepared_source):
        return result

    if not _is_structured_release_candidate(candidate):
        return result

    adjusted = dict(result)
    adjusted["score"] = LOW_INFORMATION_SOURCE_CONTAINMENT_SCORE
    adjusted["reason"] = "low_information_source_containment_fallback"
    return adjusted


def _prepare_subtitle(subtitle: dict[str, Any]) -> dict[str, Any]:
    direct_release_name = _subtitle_release_name(subtitle)
    comment_releases = [_prepare_release_text(value) for value in _extract_comment_release_candidates(subtitle)]

    return {
        "original": subtitle,
        "direct_release": _prepare_release_text(direct_release_name) if direct_release_name else None,
        "comment_releases": comment_releases,
        "is_ai_generated": _is_ai_generated_subtitle(subtitle),
    }


def _prepare_release_text(value: str | None) -> dict[str, Any]:
    raw = (value or "").strip()
    normalized = _normalize_release_name(raw)
    meaningful_tokens = _meaningful_tokens(normalized)
    release_group = _extract_release_group(raw)
    source_type = _release_source_type(normalized)
    quality_rank = _quality_rank_from_text(normalized)

    return {
        "raw": raw,
        "normalized": normalized,
        "meaningful_tokens": meaningful_tokens,
        "release_group": release_group,
        "source_type": source_type,
        "release_family": RELEASE_FAMILY_MAP.get(source_type),
        "quality_rank": quality_rank,
        "is_prerelease": source_type in PRERELEASE_TYPES,
    }


def _is_bare_generic_subtitle_candidate(candidate: dict[str, Any]) -> bool:
    # "Apt Pupil (1998)" names no release any more than "Apt Pupil" does: the year
    # must not lift a title-only subtitle to a full containment match for every source.
    title_tokens = {token for token in candidate["meaningful_tokens"] if not _is_year_token(token)}
    return (
        len(title_tokens) <= 2
        and not candidate["release_group"]
        and not candidate["source_type"]
        and not candidate["quality_rank"]
    )


def _is_year_token(token: str) -> bool:
    return bool(re.fullmatch(r"(?:19|20)\d\d", token))


def _is_low_information_source(prepared_source: dict[str, Any]) -> bool:
    # A year adds no release identity: "Apt Pupil (1998).mkv" says as little as "Apt Pupil".
    title_tokens = {token for token in prepared_source["meaningful_tokens"] if not _is_year_token(token)}
    return (
        len(title_tokens) <= 2
        and not prepared_source["release_group"]
        and not prepared_source["source_type"]
    )


def _is_structured_release_candidate(candidate: dict[str, Any]) -> bool:
    return bool(
        candidate["release_group"]
        or candidate["source_type"]
        or candidate["quality_rank"]
        or len(candidate["meaningful_tokens"]) >= 3
    )


def _source_release_name(source: dict[str, Any]) -> str:
    for key in ("release_name", "name", "filename", "source"):
        value = source.get(key)
        if value:
            return str(value)
    return ""


def _subtitle_release_name(subtitle: dict[str, Any]) -> str:
    for key in ("release_name", "filename", "name"):
        value = subtitle.get(key)
        if value:
            return _clean_subtitle_release_name(str(value))
    return ""


def _clean_subtitle_release_name(value: str) -> str:
    cleaned = _strip_known_extension(value.strip())
    cleanup_patterns = (
        r"(?i)(?:[._ -](?:track|trk)\d+)(?:[._ -]*\[[^\]]+\])*$",
        r"(?i)(?:[\s._-]*\[[a-z]{2,4}\])+$",
        r"(?i)(?:[\s._-](?:sdh|hi|cc|forced))+$",
    )
    for pattern in cleanup_patterns:
        cleaned = re.sub(pattern, "", cleaned)
    return cleaned.strip(" .-_")


def _normalize_release_name(value: str) -> str:
    base = _strip_known_extension(value.strip()).lower()
    base = re.sub(r"\[([^\]]*)\]", _normalize_bracketed_segment, base)
    base = base.replace("&", " and ")
    base = re.sub(r"[^a-z0-9]+", " ", base)
    base = re.sub(r"\s+", " ", base).strip()
    return base


def _normalize_bracketed_segment(match: re.Match[str]) -> str:
    content = match.group(1).strip()
    if _should_preserve_bracket_content(content):
        return f" {content} "
    return " "


def _should_preserve_bracket_content(content: str) -> bool:
    normalized = _strip_known_extension(content.strip()).lower()
    if not normalized:
        return False

    tokens = [token for token in re.split(r"[^a-z0-9]+", normalized) if token]
    if not tokens:
        return False

    if all(token.isalpha() and len(token) <= 4 for token in tokens):
        return False

    if any(token in BRACKET_TECH_TOKENS for token in tokens):
        return True

    if any(re.fullmatch(r"\d{4}", token) for token in tokens):
        return True

    if any(re.search(r"\d", token) for token in tokens) and len(tokens) > 1:
        return True

    return False


def _extract_release_group(value: str) -> str | None:
    cleaned = _strip_known_extension(value.strip())
    cleaned = re.sub(r"(?i)(?:[.\-_](?:rartv|eztv|tgx|ettv|publichd))+\.*$", "", cleaned)
    cleaned = cleaned.rstrip(".-_ ")
    match = re.search(r"-([A-Za-z0-9]+)(?:\[[^\]]+\])?\s*$", cleaned)
    if not match:
        return None
    return match.group(1).lower()


def _strip_known_extension(value: str) -> str:
    # Some scrapers end names with a stray dot: "...REMUX-FraMeSToR.mkv.".
    trimmed = value.rstrip(". ")
    lowered = trimmed.lower()
    for extension in KNOWN_EXTENSIONS:
        if lowered.endswith(extension):
            return trimmed[: -len(extension)]
    return value


def _extract_comment_release_candidates(subtitle: dict[str, Any]) -> list[str]:
    comments = _strip_superscript_footnotes(str(subtitle.get("comment", "") or ""))
    if not comments:
        return []

    candidates: list[str] = []
    patterns = (
        r"(?i)(?:release|source|sync|resynced|for)\s*[:\-]\s*([A-Za-z0-9.\-\[\] ]{6,})",
        r"(?i)\b([A-Za-z0-9]+(?:[.\-][A-Za-z0-9\[\]]+){3,})\b",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, comments):
            candidate = match.group(1).strip(" .,-")
            if candidate:
                candidates.append(candidate)

    unique_candidates: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized = _normalize_release_name(candidate)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        unique_candidates.append(candidate)
    return unique_candidates


def _strip_superscript_footnotes(value: str) -> str:
    return SUPERSCRIPT_FOOTNOTE_PATTERN.sub("", value)


def _is_ai_generated_subtitle(subtitle: dict[str, Any]) -> bool:
    ai_flag = _coerce_optional_bool(subtitle.get("ai_translated"))
    machine_flag = _coerce_optional_bool(subtitle.get("machine_translated"))

    if ai_flag is True or machine_flag is True:
        return True
    if ai_flag is False or machine_flag is False:
        return False

    fields = [
        str(subtitle.get("comment", "") or ""),
        str(subtitle.get("name", "") or ""),
        str(subtitle.get("filename", "") or ""),
        str(subtitle.get("release_name", "") or ""),
    ]
    haystack = " ".join(fields).lower()
    return any(hint in haystack for hint in AI_HINTS)


def _coerce_optional_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes"}:
            return True
        if normalized in {"false", "0", "no"}:
            return False
    return bool(value)


def _meaningful_tokens(normalized_value: str) -> set[str]:
    tokens = set()
    for token in normalized_value.split():
        if len(token) <= 2:
            continue
        if token in COMMON_TOKENS:
            continue
        if token.isdigit() and len(token) != 4:
            continue
        tokens.add(token)
    return tokens


def _source_quality_rank(source: dict[str, Any], prepared_source: dict[str, Any]) -> int:
    explicit_quality = str(source.get("quality", "") or "")
    for value in (explicit_quality, prepared_source["normalized"], prepared_source["raw"]):
        rank = _quality_rank_from_text(value)
        if rank:
            return rank
    return 0


def _quality_rank_from_text(value: str) -> int:
    normalized = _normalize_release_name(value)
    tokens = set(normalized.split())
    for label in ("2160p", "4k", "1080p", "720p", "480p", "sd"):
        if label in tokens:
            return QUALITY_RANKS[label]
    return 0


def _release_source_type(normalized_value: str) -> str | None:
    patterns = (
        ("telesync", r"\b(?:telesync|hdts)\b"),
        ("cam", r"\b(?:camrip|hdcam|cam)\b"),
        ("telecine", r"\btelecine\b"),
        ("screener", r"\b(?:screener|dvdscr|r5)\b"),
        ("dvdrip", r"\bdvdrip\b"),
        ("webrip", r"\bwebrip\b"),
        ("webdl", r"\bweb\s+dl\b"),
        ("bluray", r"\bbluray\b"),
        ("bdrip", r"\bbdrip\b"),
        ("brrip", r"\bbrrip\b"),
        ("hdrip", r"\bhdrip\b"),
        ("web", r"\bweb\b"),
        ("dcp", r"\bdcp\b"),
    )
    for label, pattern in patterns:
        if re.search(pattern, normalized_value):
            return label
    return None


def _episode_markers(normalized_value: str) -> set[str]:
    return set(re.findall(r"\bs\d{1,2}e\d{1,3}\b", normalized_value))


def _has_episode_marker(normalized_value: str) -> bool:
    return bool(_episode_markers(normalized_value))


def _has_matching_episode_marker(source_normalized: str, subtitle_normalized: str) -> bool:
    source_markers = _episode_markers(source_normalized)
    if not source_markers:
        return False
    return bool(source_markers & _episode_markers(subtitle_normalized))


def _source_identity_tokens(prepared_source: dict[str, Any]) -> set[str]:
    normalized = prepared_source["normalized"]
    match = re.search(r"\bs\d{1,2}e\d{1,3}\b", normalized)
    title_part = normalized[: match.start()] if match else normalized
    ignored = {"the", "a", "an", "and", "of", "in", "on", "to", "for"}
    return {
        token
        for token in _meaningful_tokens(title_part)
        if token not in ignored and not re.fullmatch(r"\d{4}", token)
    }


def _has_title_identity_overlap(
    prepared_source: dict[str, Any],
    prepared_subtitle_release: dict[str, Any],
) -> bool:
    source_identity_tokens = _source_identity_tokens(prepared_source)
    if not source_identity_tokens:
        return False
    return bool(source_identity_tokens & prepared_subtitle_release["meaningful_tokens"])


def _source_size_value(source: dict[str, Any]) -> float:
    value = source.get("size")
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _is_containment_match(left: str, right: str) -> bool:
    if not left or not right or left == right:
        return False
    return left in right or right in left


def _empty_match() -> dict[str, Any]:
    return {
        "score": 0,
        "subtitle": None,
        "reason": "no_useful_match",
        "used_comments_fallback": False,
        "subtitle_release_name": None,
        "subtitle_release_group": None,
        "subtitle_source_type": None,
        "subtitle_is_prerelease": False,
        "token_overlap": 0,
        "ai_penalty_applied": 0,
        "prerelease_penalty_applied": 0,
        "comment_candidate_count": 0,
        "matched_subtitle_is_translated": False,
        "_subtitle_index": 10**9,
    }
