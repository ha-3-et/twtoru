import argparse
import asyncio
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from twscrape import API
from twscrape.models import parse_tweets, parse_user, parse_users


def parse_args():
    parser = argparse.ArgumentParser(
        description="Xの投稿を取得し、tweets_ja.jsonl に保存します。引数なしならメニューを表示します。",
        epilog=(
            "例:\n"
            "  python main.py                         メニューを開く\n"
            "  python main.py USERNAME               取得または続きから取得\n"
            "  python main.py USERNAME --recheck     全期間を再確認して不足分を追加"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("username", nargs="?", help="取得対象のXユーザー名（@は省略可）")
    parser.add_argument(
        "--limit",
        type=int,
        default=1000,
        help="1回の実行で追加する最大件数 (既定: 1000)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("tweets_ja.jsonl"),
        help="保存先のJSONLファイル (既定: tweets_ja.jsonl)",
    )
    parser.add_argument(
        "--recheck",
        action="store_true",
        help="全期間を再確認し、JSONLにない投稿を追加する",
    )
    return parser.parse_args()


def interactive_menu() -> tuple[str, bool] | None:
    while True:
        print("\nX投稿取得メニュー")
        print("  1. 投稿を取得する（前回の続きから）")
        print("  2. 全期間を再確認する（抜けている投稿を追加）")
        print("  3. Cookieアカウントの登録方法を見る")
        print("  0. 終了")
        choice = input("番号を選んでください: ").strip()

        if choice == "0":
            return None
        if choice == "3":
            print("\nPowerShellで次のコマンドを実行し、表示された入力欄にCookieを貼り付けます。")
            print("  twscrape --db .\\accounts.db add_cookie account2")
            print("登録後は、このメニューに戻って取得を選んでください。")
            continue
        if choice not in {"1", "2"}:
            print("1、2、3、0 のいずれかを入力してください。")
            continue

        username = input("取得するXのユーザー名（@は省略可）: ").strip().lstrip("@")
        if not username:
            print("ユーザー名を入力してください。")
            continue
        return username, choice == "2"


def parse_day(value) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def read_existing_posts(output: Path) -> tuple[set[str], date | None, date | None]:
    ids = set()
    oldest_day = None
    newest_day = None
    if not output.exists():
        return ids, oldest_day, newest_day

    with output.open("r", encoding="utf-8") as file:
        for line in file:
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            post_id = record.get("id_str") or record.get("id")
            if post_id is not None:
                ids.add(str(post_id))
            post_day = parse_day(record.get("date"))
            if post_day and (oldest_day is None or post_day < oldest_day):
                oldest_day = post_day
            if post_day and (newest_day is None or post_day > newest_day):
                newest_day = post_day
    return ids, oldest_day, newest_day


TIMELINE = "user_tweets_and_replies"
JST = timezone(timedelta(hours=9))


def jsonl_dumps(record) -> str:
    return (
        json.dumps(record, ensure_ascii=False, default=str)
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def tweet_type(tweet) -> str:
    if tweet.retweetedTweet is not None or tweet.retweetedTweetId is not None or tweet.retweetedTweetIdStr:
        return "repost"
    if tweet.quotedTweet is not None or tweet.isQuoteStatus:
        return "quote"
    if tweet.inReplyToTweetId is not None:
        return "reply"
    return "tweet"


def tweet_record(tweet) -> dict:
    record = tweet.dict()
    record["type"] = tweet_type(tweet)
    localize_timestamps(record)
    expand_tco_links(record)
    return upgrade_profile_images(record)


def localize_timestamps(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"date", "created", "createdAt", "created_at"} and isinstance(item, str):
                try:
                    timestamp = datetime.fromisoformat(item.replace("Z", "+00:00"))
                    if timestamp.tzinfo is None:
                        timestamp = timestamp.replace(tzinfo=timezone.utc)
                    value[key] = timestamp.astimezone(JST).isoformat()
                except ValueError:
                    pass
            else:
                localize_timestamps(item)
    elif isinstance(value, list):
        for item in value:
            localize_timestamps(item)
    return value


def expand_tco_links(value):
    if isinstance(value, dict):
        content = value.get("rawContent")
        links = value.get("links")
        if isinstance(content, str) and isinstance(links, list):
            for link in links:
                if isinstance(link, dict):
                    tcourl = link.get("tcourl")
                    expanded = link.get("url")
                    if isinstance(tcourl, str) and isinstance(expanded, str) and tcourl and expanded:
                        content = content.replace(tcourl, expanded)
            value["rawContent"] = content

        description = value.get("rawDescription")
        desc_links = value.get("descriptionLinks")
        if isinstance(description, str) and isinstance(desc_links, list):
            for link in desc_links:
                if isinstance(link, dict):
                    tcourl = link.get("tcourl")
                    expanded = link.get("url")
                    if isinstance(tcourl, str) and isinstance(expanded, str) and tcourl and expanded:
                        description = description.replace(tcourl, expanded)
            value["rawDescription"] = description

        for item in value.values():
            expand_tco_links(item)
    elif isinstance(value, list):
        for item in value:
            expand_tco_links(item)
    return value


def upgrade_profile_images(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"profileImageUrl", "profile_image_url", "profile_image_url_https"} and isinstance(item, str):
                value[key] = item.replace("_normal.", "_400x400.")
            else:
                upgrade_profile_images(item)
    elif isinstance(value, list):
        for item in value:
            upgrade_profile_images(item)
    return value


def user_external_url(user) -> str:
    links = getattr(user, "descriptionLinks", None) or []
    description = getattr(user, "rawDescription", "") or ""
    for link in links:
        candidate = getattr(link, "url", None) or ""
        tcourl = getattr(link, "tcourl", None) or ""
        if candidate and (not tcourl or tcourl not in description) and candidate not in description:
            return candidate
    return ""


def user_record(user) -> dict:
    record = user.dict()
    record["profileExternalUrl"] = user_external_url(user)
    localize_timestamps(record)
    expand_tco_links(record)
    return upgrade_profile_images(record)


def read_existing_user_ids(output: Path) -> set[str]:
    existing_ids: set[str] = set()
    if not output.exists():
        return existing_ids
    try:
        with output.open("r", encoding="utf-8") as file:
            for line in file:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                uid = data.get("id_str") or data.get("id")
                if uid is not None:
                    existing_ids.add(str(uid))
    except OSError:
        pass
    return existing_ids


def save_follow_state(
    state_path: Path,
    username: str,
    relation: str,
    user_id: int,
    cursor,
    complete: bool = False,
):
    state = {
        "username": username,
        "relation": relation,
        "user_id": str(user_id),
        "cursor": cursor,
        "complete": complete,
    }
    temporary_path = state_path.with_suffix(state_path.suffix + ".tmp")
    temporary_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    temporary_path.replace(state_path)


def is_stopped(stop_event) -> bool:
    return stop_event is not None and stop_event.is_set()


def normalize_username(raw: str) -> str:
    value = raw.strip().replace("\u3000", " ").strip()
    match = re.search(r"https?://(?:www\.)?(?:x|twitter)\.com/([^/?#\s]+)", value, re.IGNORECASE)
    if match:
        value = match.group(1)
    value = value.lstrip("@＠").strip()
    return value


async def resolve_user(api: API, raw_username: str):
    username = normalize_username(raw_username)
    if not username:
        raise ValueError("ユーザー名が空です。X のユーザー名（@やURLを除くID）を入力してください。")

    accounts = await api.pool.accounts_info()
    if not any(acc.get("active") and acc.get("logged_in") for acc in accounts):
        raise RuntimeError("有効な Cookie アカウントがありません。「設定 → Cookieアカウント」を確認してください。")

    rep = await api.user_by_login_raw(username)
    if rep is None:
        accounts = await api.pool.accounts_info()
        if not any(acc.get("active") and acc.get("logged_in") for acc in accounts):
            raise RuntimeError("X アカウントがアクセス制限または無効になった可能性があります。「設定 → Cookieアカウント」を確認してください。")
        raise RuntimeError(f"@{username} のユーザー情報を取得できませんでした（通信エラーまたは一時的な制限の可能性があります）。")

    user = parse_user(rep)
    if user is not None:
        return user, username

    detail = ""
    try:
        data = rep.json()
        errors = data.get("errors") if isinstance(data, dict) else None
        if errors:
            first = errors[0]
            detail = str(first.get("message") or first)
        else:
            result = ((data or {}).get("data") or {}).get("user", {}).get("result") or {}
            if result.get("__typename") == "UserUnavailable":
                reason = result.get("reason") or "利用不可"
                detail = f"アカウントが利用不可です（{reason}）"
    except Exception:
        pass

    if detail:
        raise RuntimeError(f"@{username} の情報を取得できませんでした: {detail}")
    raise RuntimeError(f"ユーザー @{username} が見つかりませんでした。ユーザー名（@やURLを除くID）や凍結・削除状況を確認してください。")


async def fetch_follows(username: str, relation: str, output: Path, limit: int = 1000, stop_event=None):
    if relation not in {"following", "followers"}:
        raise ValueError("取得対象は following または followers を指定してください")
    label = "フォロー中" if relation == "following" else "フォロワー"
    api = API(wait_timeout=None, wait_interval=5.0)
    user, username = await resolve_user(api, username)

    output.parent.mkdir(parents=True, exist_ok=True)
    state_path = output.with_suffix(output.suffix + ".state.json")
    existing_ids = read_existing_user_ids(output)
    cursor = None
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if (
                state.get("username", "").casefold() == username.casefold()
                and state.get("relation") == relation
                and str(state.get("user_id")) == str(user.id)
            ):
                if state.get("complete"):
                    print(f"@{username} の{label}は最後まで取得済みです（保存済み: {len(existing_ids)} 件）。続きからやり直す場合は .state.json を削除してください。")
                    return
                cursor = state.get("cursor")
                if cursor:
                    print(f"前回の続きから再開します（保存済み: {len(existing_ids)} 件）。")
        except (OSError, json.JSONDecodeError):
            print(f"再開状態ファイル {state_path} を読み込めなかったため、先頭から重複をスキップして取得します。")

    max_add = limit if limit and limit > 0 else None
    saved_count = 0
    cancelled = False
    limit_reached = False
    kv = {"cursor": cursor} if cursor else None

    print(f"@{username} の{label}を取得開始します（出力: {output} / 既存: {len(existing_ids)} 件）")
    raw_stream = (
        api.following_raw(user.id, limit=-1, kv=kv)
        if relation == "following"
        else api.followers_raw(user.id, limit=-1, kv=kv)
    )

    try:
        with output.open("a", encoding="utf-8", newline="\n") as file:
            async for response in raw_stream:
                if is_stopped(stop_event):
                    cancelled = True
                    break
                next_cursor = api._get_cursor(response.json())
                users = list(parse_users(response))
                for target_user in users:
                    if is_stopped(stop_event):
                        cancelled = True
                        break
                    user_id = str(getattr(target_user, "id_str", None) or getattr(target_user, "id", ""))
                    if not user_id or user_id in existing_ids:
                        continue
                    if max_add is not None and saved_count >= max_add:
                        limit_reached = True
                        break
                    existing_ids.add(user_id)
                    file.write(jsonl_dumps(user_record(target_user)) + "\n")
                    saved_count += 1
                    if saved_count % 100 == 0:
                        file.flush()
                        print(f"{label}を {saved_count} 件追加しました（合計 {len(existing_ids)} 件）…")
                file.flush()
                if cancelled:
                    save_follow_state(state_path, username, relation, user.id, cursor, complete=False)
                    break
                if limit_reached:
                    save_follow_state(state_path, username, relation, user.id, cursor, complete=False)
                    break
                cursor = next_cursor
                save_follow_state(state_path, username, relation, user.id, cursor, complete=False)
                if not next_cursor:
                    save_follow_state(state_path, username, relation, user.id, None, complete=True)
                    break
    except asyncio.CancelledError:
        save_follow_state(state_path, username, relation, user.id, cursor, complete=False)
        print(f"中止しました: 今回は {saved_count} 件追加（合計 {len(existing_ids)} 件）。次回は続きから再開できます。")
        raise

    if cancelled:
        print(f"中止しました: 今回は {saved_count} 件追加（合計 {len(existing_ids)} 件）。次回は続きから再開できます。")
    elif limit_reached:
        print(f"上限件数に達したため停止しました: 今回は {saved_count} 件追加（合計 {len(existing_ids)} 件）。続きは再実行で取得できます。")
    else:
        print(f"完了: @{username} の{label}を {saved_count} 件追加しました（合計 {len(existing_ids)} 件 / {output}）。")


def save_state(
    state_path: Path,
    username: str,
    user_id: int,
    cursor,
    oldest_id,
    search_until: date | None,
    timeline_exhausted: bool,
    complete: bool = False,
):
    state = {
        "username": username,
        "user_id": str(user_id),
        "timeline": TIMELINE,
        "cursor": cursor,
        "oldest_id": oldest_id,
        "search_until": search_until.isoformat() if search_until else None,
        "timeline_exhausted": timeline_exhausted,
        "complete": complete,
    }
    temporary_path = state_path.with_suffix(state_path.suffix + ".tmp")
    temporary_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    temporary_path.replace(state_path)


async def fetch_reply_parents(api: API, tweets):
    parents = {}
    for tweet in tweets:
        parent_id = tweet.inReplyToTweetId
        if parent_id is None or parent_id in parents:
            continue
        try:
            parents[parent_id] = await api.tweet_details(parent_id)
        except Exception as error:
            print(f"Could not fetch reply parent {parent_id}: {error}")
    return parents


async def append_tweets(api: API, file, tweets, user_id: int | None, existing_ids: set[str], limit: int, saved_count: int):
    new_tweets = []
    for tweet in tweets:
        if user_id is not None and str(tweet.user.id) != str(user_id):
            continue
        post_id = str(tweet.id_str or tweet.id)
        if post_id in existing_ids:
            continue
        if saved_count >= limit:
            break
        new_tweets.append(tweet)
        existing_ids.add(post_id)
        saved_count += 1

    if new_tweets:
        reply_parents = await fetch_reply_parents(api, new_tweets)
        for tweet in new_tweets:
            record = tweet_record(tweet)
            parent = reply_parents.get(tweet.inReplyToTweetId)
            if parent is not None:
                record["replyParent"] = tweet_record(parent)
            file.write(jsonl_dumps(record) + "\n")
        file.flush()
    return saved_count


async def fetch_search_results(query: str, limit: int, output: Path, username: str | None = None, stop_event=None):
    if limit < 1:
        raise ValueError("--limit must be at least 1")
    api = API(wait_timeout=None, wait_interval=5.0)
    user_id = None
    if username:
        user, username = await resolve_user(api, username)
        user_id = user.id

    output.parent.mkdir(parents=True, exist_ok=True)
    existing_ids, _, _ = read_existing_posts(output)
    saved_count = 0
    with output.open("a", encoding="utf-8", newline="\n") as file:
        async for response in api.search_raw(query, limit=-1):
            if is_stopped(stop_event):
                print(f"中止しました: 今回は {saved_count} 件を {output} に追記済みです。")
                return
            tweets = list(parse_tweets(response))
            saved_count = await append_tweets(api, file, tweets, user_id, existing_ids, limit, saved_count)
            if saved_count >= limit:
                break
    print(f"Search appended {saved_count} posts to {output}")


async def recheck_history(api: API, user, username: str, limit: int, output: Path, existing_ids: set[str], last_day: date, stop_event=None):
    state_path = output.with_suffix(output.suffix + ".recheck.json")
    joined_day = parse_day(user.created) or last_day
    scan_day = max(last_day, date.today())
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if state.get("username", "").casefold() == username.casefold() and str(state.get("user_id")) == str(user.id):
                saved_day = parse_day(state.get("next_day"))
                if saved_day:
                    scan_day = saved_day
        except (OSError, json.JSONDecodeError):
            print(f"Could not read {state_path}; restarting the recheck.")

    saved_count = 0
    paused_for_accounts = False
    cancelled = False
    with output.open("a", encoding="utf-8", newline="\n") as file:
        while scan_day >= joined_day and saved_count < limit:
            if is_stopped(stop_event):
                cancelled = True
                break
            window_end = scan_day
            window_start = max(joined_day, window_end - timedelta(days=6))
            until_day = window_end + timedelta(days=1)
            query = f"from:{username} since:{window_start.isoformat()} until:{until_day.isoformat()}"
            print(f"再確認中: {window_start} 〜 {window_end}（{query}）")
            before_count = saved_count

            account_rows = await api.pool.accounts_info()
            if not any(row["active"] and row["logged_in"] for row in account_rows):
                paused_for_accounts = True
                break

            day_finished = True
            async for response in api.search_raw(query, limit=-1):
                if is_stopped(stop_event):
                    day_finished = False
                    cancelled = True
                    break
                tweets = list(parse_tweets(response))
                saved_count = await append_tweets(api, file, tweets, user.id, existing_ids, limit, saved_count)
                if saved_count >= limit:
                    day_finished = False
                    break

            if cancelled:
                break

            account_rows = await api.pool.accounts_info()
            if not any(row["active"] and row["logged_in"] for row in account_rows):
                day_finished = False
                paused_for_accounts = True

            if day_finished:
                added = saved_count - before_count
                if added > 0:
                    print(f"  → 不足投稿を {added} 件追加（今回の合計: {saved_count} 件）")
                scan_day = window_start - timedelta(days=1)
            state = {
                "username": username,
                "user_id": str(user.id),
                "next_day": scan_day.isoformat(),
            }
            temporary_path = state_path.with_suffix(state_path.suffix + ".tmp")
            temporary_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            temporary_path.replace(state_path)
            if paused_for_accounts:
                break

    print(f"再確認結果: 不足投稿を {saved_count} 件 {output} に追記しました。")
    if cancelled:
        print(f"中止しました: {scan_day} から再確認を再開できます。")
    elif paused_for_accounts:
        print(f"再確認を一時停止しました（{scan_day}）: 有効な Cookie アカウントがありません。再有効化後に続きから再開できます。")
    elif scan_day < joined_day:
        state_path.unlink(missing_ok=True)
        print(f"アカウント作成日（{joined_day}）までの全期間再確認が完了しました。")
    else:
        print(f"次回は {scan_day} から再確認を続けられます（状態ファイル: {state_path}）。")


async def fetch_posts(username: str, limit: int, output: Path, recheck: bool = False, stop_event=None):
    if limit < 1:
        raise ValueError("--limit must be at least 1")

    api = API(wait_timeout=None, wait_interval=5.0)
    user, username = await resolve_user(api, username)

    output.parent.mkdir(parents=True, exist_ok=True)
    state_path = output.with_suffix(output.suffix + ".state.json")
    existing_ids, existing_oldest_day, existing_newest_day = read_existing_posts(output)
    if recheck:
        if existing_newest_day is None:
            raise RuntimeError("The output file has no dated posts to recheck.")
        await recheck_history(api, user, username, limit, output, existing_ids, existing_newest_day, stop_event=stop_event)
        return
    oldest_id = None
    cursor = None
    search_until = existing_oldest_day
    timeline_exhausted = False
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if (
                state.get("username", "").casefold() == username.casefold()
                and str(state.get("user_id")) == str(user.id)
                and state.get("timeline") == TIMELINE
            ):
                cursor = state.get("cursor")
                oldest_id = state.get("oldest_id")
                search_until = parse_day(state.get("search_until")) or existing_oldest_day
                timeline_exhausted = bool(state.get("timeline_exhausted"))
                if state.get("complete") and state.get("search_until") is not None:
                    print(f"過去投稿の取得は完了済みです（最古ID: {oldest_id}）。最新の投稿を確認します。")
                    latest_added = 0
                    seen_pages = 0
                    with output.open("a", encoding="utf-8", newline="\n") as file:
                        async for response in api.user_tweets_and_replies_raw(user.id, limit=-1):
                            if is_stopped(stop_event):
                                print(f"中止しました: 今回は {latest_added} 件追記済みです。")
                                return
                            tweets = list(parse_tweets(response))
                            new_tweets = []
                            user_tweets_on_page = 0
                            for tweet in tweets:
                                if str(tweet.user.id) != str(user.id):
                                    continue
                                user_tweets_on_page += 1
                                post_id = str(tweet.id_str or tweet.id)
                                if post_id in existing_ids:
                                    continue
                                if latest_added >= limit:
                                    break
                                new_tweets.append(tweet)
                                existing_ids.add(post_id)
                                latest_added += 1
                            if new_tweets:
                                seen_pages = 0
                                reply_parents = await fetch_reply_parents(api, new_tweets)
                                for tweet in new_tweets:
                                    record = tweet_record(tweet)
                                    parent = reply_parents.get(tweet.inReplyToTweetId)
                                    if parent is not None:
                                        record["replyParent"] = tweet_record(parent)
                                    file.write(jsonl_dumps(record) + "\n")
                                file.flush()
                            elif user_tweets_on_page > 0:
                                seen_pages += 1
                            else:
                                break
                            if latest_added >= limit or seen_pages >= 2:
                                break
                    if latest_added:
                        print(f"新しい投稿を {latest_added} 件追記しました。")
                    else:
                        print("新しい投稿はありませんでした。")
                    return
            else:
                print("The saved cursor belongs to a different timeline; restarting from the newest page and skipping saved IDs.")
        except (OSError, json.JSONDecodeError):
            print(f"Could not read continuation state {state_path}; starting from the newest page.")

    saved_count = 0
    joined_day = parse_day(user.created)
    with output.open("a", encoding="utf-8", newline="\n") as file:
        if not timeline_exhausted:
            timeline_limit_reached = False
            async for response in api.user_tweets_and_replies_raw(
                user.id,
                limit=-1,
                kv={"cursor": cursor} if cursor else None,
            ):
                if is_stopped(stop_event):
                    save_state(state_path, username, user.id, cursor, oldest_id, search_until, False)
                    print(f"中止しました: 今回は {saved_count} 件追記済みです（次回は続きから再開できます）。")
                    return
                next_cursor = api._get_cursor(response.json())
                tweets = list(parse_tweets(response))
                new_tweets = []
                for tweet in tweets:
                    if str(tweet.user.id) != str(user.id):
                        continue
                    post_id = str(tweet.id_str or tweet.id)
                    if post_id in existing_ids:
                        continue
                    if saved_count >= limit:
                        timeline_limit_reached = True
                        break
                    new_tweets.append(tweet)
                    existing_ids.add(post_id)
                    saved_count += 1
                    oldest_id = post_id

                if new_tweets:
                    reply_parents = await fetch_reply_parents(api, new_tweets)
                    for tweet in new_tweets:
                        record = tweet_record(tweet)
                        parent = reply_parents.get(tweet.inReplyToTweetId)
                        if parent is not None:
                            record["replyParent"] = tweet_record(parent)
                        file.write(jsonl_dumps(record) + "\n")
                    file.flush()

                if not timeline_limit_reached:
                    cursor = next_cursor
                    save_state(state_path, username, user.id, cursor, oldest_id, search_until, False)
                if timeline_limit_reached or saved_count >= limit:
                    timeline_limit_reached = True
                    break

            if not timeline_limit_reached:
                timeline_exhausted = True
                save_state(state_path, username, user.id, cursor, oldest_id, search_until, True)
                print("The account timeline ended; continuing with date-window search for older posts.")

        if saved_count < limit and search_until and joined_day:
            while search_until >= joined_day and saved_count < limit:
                if is_stopped(stop_event):
                    save_state(state_path, username, user.id, cursor, oldest_id, search_until, True)
                    print(f"中止しました: 今回は {saved_count} 件追記済みです（次回は続きから再開できます）。")
                    return
                window_end = search_until
                window_start = max(joined_day, window_end - timedelta(days=6))
                query = f"from:{username} since:{window_start.isoformat()} until:{window_end.isoformat()}"
                print(f"Searching {window_start} through {window_end}: {query}")
                window_limit_reached = False

                async for response in api.search_raw(query, limit=-1):
                    if is_stopped(stop_event):
                        save_state(state_path, username, user.id, cursor, oldest_id, search_until, True)
                        print(f"中止しました: 今回は {saved_count} 件追記済みです（次回は続きから再開できます）。")
                        return
                    tweets = list(parse_tweets(response))
                    new_tweets = []
                    for tweet in tweets:
                        post_id = str(tweet.id_str or tweet.id)
                        if post_id in existing_ids:
                            continue
                        if saved_count >= limit:
                            window_limit_reached = True
                            break
                        new_tweets.append(tweet)
                        existing_ids.add(post_id)
                        saved_count += 1
                        oldest_id = post_id

                    if new_tweets:
                        reply_parents = await fetch_reply_parents(api, new_tweets)
                        for tweet in new_tweets:
                            record = tweet_record(tweet)
                            parent = reply_parents.get(tweet.inReplyToTweetId)
                            if parent is not None:
                                record["replyParent"] = tweet_record(parent)
                            file.write(jsonl_dumps(record) + "\n")
                        file.flush()

                    if window_limit_reached or saved_count >= limit:
                        window_limit_reached = True
                        break

                if window_limit_reached:
                    save_state(state_path, username, user.id, cursor, oldest_id, search_until, True)
                    break

                search_until = window_start - timedelta(days=1)
                complete = search_until < joined_day
                save_state(state_path, username, user.id, cursor, oldest_id, search_until, True, complete)

    print(f"Appended {saved_count} posts/replies for @{username} to {output}")
    print(f"Continuation state: {state_path} (oldest saved post ID: {oldest_id})")


def main():
    args = parse_args()
    username = args.username
    recheck = args.recheck
    if len(sys.argv) == 1:
        selection = interactive_menu()
        if selection is None:
            print("終了しました。")
            return
        username, recheck = selection
    elif not username:
        username = input("取得するXのユーザー名（@は省略可）: ").strip().lstrip("@")
        if not username:
            raise SystemExit("ユーザー名が入力されていません。")
    asyncio.run(fetch_posts(username, args.limit, args.output, recheck))


if __name__ == "__main__":
    main()
