"""社区信息流的排序与补量。

产品形态是「一个流 + 三档地域筛选」，不是按地区拆成多个广场。原因很直接：
老人每日发帖量极低，一旦按区拆开，每个区都会变成空页面。所以这里做两件事：

1. 排序——同一条流里，把「离得近、时间新、有人等回应」的帖子往前排；
2. 补量——本小区不足 min_items 条时，自动向下补全市、再补全国，并给出说明文案，
   让地域筛选永远不落到空白页。

只使用 Python 标准库，不训练任何模型，不联网。
"""

from __future__ import annotations

from datetime import datetime, timezone

__all__ = ["build_feed", "score_post", "LEVELS", "LEVEL_LABELS"]

LEVELS = ("community", "city", "nation")
LEVEL_LABELS = {
    "community": "本小区",
    "city": "全市",
    "nation": "全国",
}

# 地域权重：本小区最强，全国最弱。三个数不是为了精确，是为了保证
# 「昨天本小区」永远排在「今天全国」前面——老人打开先看到熟人。
REGION_WEIGHT = {
    "community": 1.0,
    "city": 0.6,
    "nation": 0.3,
}

# 内容类型加权。求助且无人回应要顶上来，这是社区真正有用的那部分。
KIND_BOOST = {
    "help": 0.5,
    "notice": 0.15,
    "chat": 0.0,
}

# 时间衰减：24 小时内满分，72 小时后降到 0.3，再往前只保留 0.1，
# 但不会归零——老人一条帖子挂三天才有人回，是常态。
FRESH_HOURS = 24.0
STALE_HOURS = 72.0
STALE_WEIGHT = 0.3
OLDEST_WEIGHT = 0.1

MIN_ITEMS = 5


def _as_dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _level_of(post_region: dict, viewer_region: dict) -> str:
    """判断这条帖子对当前用户属于哪一档。"""
    post = _as_dict(post_region)
    viewer = _as_dict(viewer_region)

    post_community = str(post.get("community") or "").strip()
    post_city = str(post.get("city") or "").strip()
    viewer_community = str(viewer.get("community") or "").strip()
    viewer_city = str(viewer.get("city") or "").strip()

    if post_community and viewer_community and post_community == viewer_community:
        if not post_city or not viewer_city or post_city == viewer_city:
            return "community"
    if post_city and viewer_city and post_city == viewer_city:
        return "city"
    return "nation"


def _parse_time(raw: object, fallback: datetime) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if isinstance(raw, str) and raw.strip():
        text = raw.strip().replace("/", "-")
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return fallback
    return fallback


def _time_weight(age_hours: float) -> float:
    if age_hours <= FRESH_HOURS:
        return 1.0
    if age_hours >= STALE_HOURS:
        return OLDEST_WEIGHT
    span = STALE_HOURS - FRESH_HOURS
    ratio = (age_hours - FRESH_HOURS) / span
    return 1.0 - ratio * (1.0 - STALE_WEIGHT)


def score_post(post: dict, viewer_region: dict, now: datetime) -> float:
    """单条帖子的排序分。地域权重乘时间衰减，再加内容类型加成。

    用乘法而不是加法：一条遥远的旧帖子，两个因子都低，乘积会更低，
    这样「本小区两小时前」和「全国三天前」的差距不会被加成项抹平。
    """
    item = _as_dict(post)
    level = _level_of(_as_dict(item.get("region")), viewer_region)
    created = _parse_time(item.get("created_at"), now)
    age_hours = max(0.0, (now - created).total_seconds() / 3600.0)

    base = REGION_WEIGHT[level] * _time_weight(age_hours)

    kind = str(item.get("kind") or "chat")
    boost = KIND_BOOST.get(kind, 0.0)
    if kind == "help" and int(item.get("replies") or 0) > 0:
        # 已经有人回应的求助不再加权：它的问题解决了，不该压着别人的帖子。
        boost = 0.0
    return round(base + boost, 4)


def _label_for(post: dict, viewer_region: dict) -> str:
    level = _level_of(_as_dict(post.get("region")), viewer_region)
    region = _as_dict(post.get("region"))
    if level == "community":
        return str(region.get("community") or "本小区")
    if level == "city":
        district = str(region.get("district") or "").strip()
        city = str(region.get("city") or "本市").strip()
        return f"{city} · {district}" if district else city
    city = str(region.get("city") or "").strip()
    return f"{city}" if city else "外地"


def _pick(posts: list, viewer_region: dict, max_level: str, now: datetime) -> list:
    limit = LEVELS.index(max_level)
    picked = []
    for post in posts:
        level = _level_of(_as_dict(post.get("region")), viewer_region)
        if LEVELS.index(level) <= limit:
            picked.append(post)
    picked.sort(key=lambda p: score_post(p, viewer_region, now), reverse=True)
    return picked


def _notice(requested: str, effective: str, requested_count: int, total: int) -> str:
    if effective == requested or total == 0:
        return ""
    start = LEVEL_LABELS[requested]
    end = LEVEL_LABELS[effective]
    if requested_count > 0:
        # 本档有内容但不够一屏，说「不多」而不是「没有」——不能让老人以为
        # 自己小区一个人都没有。
        return f"{start}今天消息不多，下面再给您补上{end}的"
    if requested == "community" and effective == "nation":
        return "本小区和全市今天都还没有新消息，下面先给您看全国的"
    return f"{start}今天还没有新消息，下面先给您看{end}的"


def build_feed(
    posts: list | None,
    viewer_region: dict | None = None,
    level: str = "community",
    now: datetime | None = None,
    min_items: int = MIN_ITEMS,
) -> dict:
    """按地域档位组装信息流，不足则自动向下补量。

    参数:
        posts: 帖子列表，每条形如
            {"id": 1, "nickname": "张阿姨", "text": "...", "kind": "help",
             "replies": 0, "region": {"city": "郑州市", "district": "金水区",
             "community": "幸福里"}, "created_at": "2026-11-09T08:00:00"}
        viewer_region: 用户所属地域，键同上。
        level: 用户所选档位，"community" | "city" | "nation"。
        now: 当前时间，缺省用 UTC 现在。
        min_items: 低于这个条数就补下一档。

    返回:
        {"posts": [...], "requested_level": ..., "effective_level": ...,
         "fallback": bool, "notice": str, "filled_from": [...]}
    """
    viewer = _as_dict(viewer_region)
    now_dt = now if isinstance(now, datetime) else datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)

    requested = level if level in LEVELS else "community"
    source = [p for p in (posts or []) if isinstance(p, dict)]

    effective = requested
    filled: list[str] = []
    chosen = _pick(source, viewer, effective, now_dt)

    for candidate in LEVELS[LEVELS.index(requested) + 1:]:
        if len(chosen) >= max(1, int(min_items)):
            break
        widened = _pick(source, viewer, candidate, now_dt)
        if len(widened) > len(chosen):
            filled.append(candidate)
            effective = candidate
            chosen = widened

    result_posts = []
    for item in chosen:
        enriched = dict(item)
        enriched["level"] = _level_of(_as_dict(item.get("region")), viewer)
        enriched["region_label"] = _label_for(item, viewer)
        enriched["score"] = score_post(item, viewer, now_dt)
        result_posts.append(enriched)

    requested_count = len(_pick(source, viewer, requested, now_dt))

    return {
        "posts": result_posts,
        "requested_level": requested,
        "effective_level": effective,
        "fallback": effective != requested,
        "notice": _notice(requested, effective, requested_count, len(result_posts)),
        "filled_from": filled,
        "total": len(result_posts),
    }
