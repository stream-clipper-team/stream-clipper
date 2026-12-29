"""Главный конвейер: ссылка/файл → анализ всего видео → лучшие моменты → готовые клипы."""
import json
import os
import numpy as np

from .config import Config
from .downloader import is_url, download_video, download_chat, resolve_remote, UserFacingError
from .signals import audio_loudness, chat_signals, chat_snippet
from .scoring import combine, pick_moments
from .utils import log, probe_duration, fmt_ts, safe_name, Cancelled


def source_link(info, t):
    url = info.get("url") or ""
    t = int(max(0, t))
    if "youtu" in url:
        return f"https://youtu.be/{info['id']}?t={t}"
    if "twitch.tv" in url and str(info.get("id", "")).lstrip("v").isdigit():
        return f"https://www.twitch.tv/videos/{str(info['id']).lstrip('v')}?t={t // 3600}h{t % 3600 // 60}m{t % 60}s"
    return None


def run(source: str, cfg: Config | None = None, chat_file: str | None = None, on_clip=None, on_moment=None) -> dict:
    """on_moment(rank, total, moment, media, words, info) — своя обработка каждого момента вместо обычной нарезки
    (например, реакция стримера поверх своего геймплея)."""
    cfg = cfg or Config()
    os.makedirs(cfg.work_dir, exist_ok=True)
    try:
        from .utils import hls_cleanup
        hls_cleanup()  # куски прошлой нарезки больше не нужны
    except Exception:
        pass

    # 1. Источник
    info = None
    if is_url(source):
        if not cfg.download_full:
            log("Открываю ссылку…")
            try:
                info = resolve_remote(source, cfg.max_height)
                if not info.get("duration"):
                    log("Сайт не сообщает длительность — придётся скачать видео")
                    info = None
            except (UserFacingError, Cancelled):
                raise
            except Exception as e:
                log(f"По ссылке напрямую не получилось ({str(e)[:120]}) — скачиваю видео целиком")
                info = None
        if info is None:
            info = download_video(source, cfg.work_dir, cfg.max_height)
        else:
            log(f"Видео: {info['title']}")
        if cfg.download_chat and not chat_file:
            chat_file = download_chat(source, cfg.work_dir, info["id"], info.get("duration"))
    else:
        if not os.path.exists(source):
            raise FileNotFoundError(source)
        base = os.path.splitext(os.path.basename(source))[0]
        info = {"path": source, "id": base, "title": base, "url": None}
    remote = bool(info.get("remote"))
    duration = float(info["duration"]) if remote else probe_duration(info["path"])
    log(f"Длительность: {fmt_ts(duration)}")

    use_llm = cfg.use_llm and bool(os.getenv("ANTHROPIC_API_KEY"))
    chat = None
    if cfg.manual:
        # 2–3. Свои таймкоды: анализ не нужен
        from .scoring import Moment
        moments = []
        for (a, b) in cfg.manual:
            a, b = max(0.0, float(a)), min(duration, float(b))
            if b - a >= 1:
                moments.append(Moment(peak=(a + b) / 2, start=a, end=b, score=0.0, reasons=["свой таймкод"]))
        log(f"Свои таймкоды: {len(moments)}")
        if not moments:
            raise UserFacingError("Таймкоды не попадают в длительность видео")
        use_llm_rank = False
    else:
        # 2. Сигналы по всему видео
        if remote:
            loud = None
            # 1) ffmpeg сам читает поток (hls/mp4) по прямой ссылке  2) через загрузчик  3) скачиваем файл
            for how in ("direct", "pipe"):
                try:
                    if how == "direct":
                        d = info.get("audio_scan") or info.get("audio") or info.get("video")
                        if not d:
                            continue
                        loud = audio_loudness(None, duration, direct=d)
                    else:
                        loud = audio_loudness(None, duration, url=source)
                    break
                except Cancelled:
                    raise
                except Exception as e:
                    log(f"Звук по ссылке ({'напрямую' if how == 'direct' else 'через загрузчик'}) не читается: {str(e)[:200]}")
            if loud is None:
                log("Скачиваю видео целиком, чтобы найти моменты по звуку")
                info = download_video(source, cfg.work_dir, cfg.max_height)
                remote = False
                duration = probe_duration(info["path"])
                loud = audio_loudness(info["path"], duration)
        else:
            loud = audio_loudness(info["path"], duration)
        jump = np.maximum(0, np.diff(loud, prepend=loud[0]))  # резкий рост громкости
        signals = {
            "loudness": (loud, cfg.w_loudness),
            "loud_jump": (jump, cfg.w_loud_jump),
        }
        chat = None
        if chat_file and os.path.exists(chat_file):
            rate, react, chat = chat_signals(chat_file, duration, cfg.chat_delay)
            signals["chat"] = (rate, cfg.w_chat)
            signals["emotes"] = (react, cfg.w_emotes)
        else:
            log("Чата нет — оцениваю только по звуку (с чатом результат заметно лучше)")

        score, zs = combine(signals, cfg.smooth_window)
        score[:5] = score[-5:] = -np.inf  # края видео дают ложные всплески (заставка, обрыв звука)

        # 3. Кандидаты (с запасом, если дальше будет ИИ)
        use_llm = cfg.use_llm and bool(os.getenv("ANTHROPIC_API_KEY"))
        n_cand = cfg.num_clips * (cfg.candidates_factor if use_llm else 1)
        moments = pick_moments(score, zs, n_cand, cfg.pre_roll, cfg.post_roll,
                               cfg.min_gap, cfg.min_score, duration)
        if not moments and np.isfinite(score).any():
            log("Ярких всплесков мало — беру самые заметные моменты, какие есть")
            moments = pick_moments(score, zs, n_cand, cfg.pre_roll, cfg.post_roll, cfg.min_gap, -1e9, duration)
        log(f"Найдено кандидатов: {len(moments)}")
        if not moments:
            log("Ярких моментов не нашлось — попробуйте снизить --min-score")
            return {"video": info, "clips": []}

        use_llm_rank = use_llm

    # Прямые ссылки на потоки живут несколько часов — после долгого анализа берём свежие
    local_dims = None

    def media():
        nonlocal local_dims
        if not remote:
            if local_dims is None:
                from .composer import probe_dims
                local_dims = probe_dims(info["path"])
            return {"src": info["path"], "headers": None, "audio_src": None, "audio_headers": None,
                    "width": local_dims[0], "height": local_dims[1]}
        v, a = info["video"], info["audio"]
        return {"src": v["url"], "headers": v["headers"],
                "audio_src": a["url"] if a else None, "audio_headers": a["headers"] if a else None,
                "width": v.get("width") or 1920, "height": v.get("height") or 1080}

    def refresh():
        nonlocal info
        if remote:
            fresh = resolve_remote(source, cfg.max_height)
            info.update(video=fresh["video"], audio=fresh["audio"], audio_scan=fresh.get("audio_scan") or info.get("audio_scan"))

    if remote:
        refresh()

    # 4. Речь и чат вокруг каждого кандидата
    ropts = dict(cfg.render or {})
    if cfg.burn_subs and ropts.get("subs_style", "off") == "off":
        ropts["subs_style"] = "classic"
    if "format" not in ropts:
        ropts["format"] = "vertical" if cfg.vertical else "horizontal"
    need_words = cfg.transcribe and (ropts.get("subs_style", "off") != "off" or use_llm or getattr(cfg, "want_words", False))
    words_by_moment = {}
    if need_words:
        try:
            from .transcribe import transcribe_range, words_to_text
            from . import transcribe as _tr
            k = 0
            while k < len(moments):
                m = moments[k]
                if k == 1 and _tr.ON_CPU:
                    keep = cfg.num_clips + max(3, cfg.num_clips // 3)
                    if len(moments) > keep:  # на процессоре 1 момент ≈ минута — берём лучших по звуку с запасом
                        log(f"Речь распознаётся на процессоре (медленно) — расшифрую {keep} лучших кандидатов из {len(moments)}")
                        moments = moments[:keep]
                log(f"Распознаю речь в моменте {k + 1} из {len(moments)}", k / len(moments))
                md = media()
                scan = info.get("audio_scan") if remote else None  # для речи хватит лёгкого потока, не 1080p
                if scan and scan.get("url"):
                    asrc, ahdr = scan["url"], scan.get("headers")
                else:
                    asrc = md["audio_src"] or md["src"]
                    ahdr = md["audio_headers"] if md["audio_src"] else md["headers"]
                w = transcribe_range(asrc, max(0, m.start - 15), min(duration, m.end + 15),
                                     cfg.whisper_model, cfg.whisper_device, cfg.language, headers=ahdr)
                words_by_moment[id(m)] = w
                m.transcript = words_to_text([x for x in w if m.start - 5 <= x["start"] <= m.end + 5])
                k += 1
        except ImportError:
            log("faster-whisper не установлен — пропускаю расшифровку")
        except Cancelled:
            raise
        except Exception as e:
            log(f"Распознавание речи не удалось ({e}) — продолжаю без него")
    if chat is not None:
        for m in moments:
            m.chat = chat_snippet(chat, m.start + cfg.chat_delay, m.end + cfg.chat_delay)

    # 5. ИИ: оценка (для автопоиска), названия и тексты-хуки
    if use_llm:
        from .llm import rerank
        before = list(moments)
        try:
            moments = rerank(moments, info["title"], cfg.llm_model)
        except Exception as e:
            log(f"Ошибка ИИ ({e}) — продолжаю без него")
            moments = before
        if use_llm_rank:
            moments.sort(key=lambda m: (m.llm_score if m.llm_score is not None else -1, m.score), reverse=True)
            moments = [m for m in moments if m.llm_score is None or m.llm_score >= 5]
    moments = moments[: cfg.num_clips] if not cfg.manual else moments

    # 6а. Своя обработка моментов
    if on_moment is not None:
        done = 0
        for rank, m in enumerate(moments, 1):
            for attempt in (1, 2):
                try:
                    on_moment(rank, len(moments), m, media(), words_by_moment.get(id(m), []), info)
                    done += 1
                    break
                except Cancelled:
                    raise
                except Exception as e:
                    if attempt == 2:
                        log(f"Пропускаю момент {rank}: {str(e)[:150]}")
                    else:
                        log(f"Момент {rank} не получился ({str(e)[:100]}) — пробую ещё раз")
                        if remote:
                            try:
                                refresh()
                            except Exception:
                                pass
        return {"video": {k: info.get(k) for k in ("title", "url", "id")}, "clips": [], "moments": done}

    # 6. Рендер клипов
    from .render import render_clip, make_thumbnail
    out_dir = os.path.join(cfg.output_dir, safe_name(info["title"], 50))
    os.makedirs(out_dir, exist_ok=True)
    src_ref = source if is_url(source) else os.path.abspath(source)
    report = {"video": {**{k: info.get(k) for k in ("title", "url", "id")}, "source": src_ref},
              "duration": duration, "clips": []}

    def save_report():
        with open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)

    for rank, m in enumerate(moments, 1):
        name = f"{rank:02d}_{fmt_ts(m.peak).replace(':', '-')}_{safe_name(m.title or 'moment', 40)}"
        out = os.path.join(out_dir, name + ".mp4")
        opts = dict(ropts)
        opts["hook"] = m.hook if (cfg.hook_mode == "ai" and m.hook) else opts.get("hook", "")
        words = words_by_moment.get(id(m), [])
        log(f"Нарезаю клип {rank} из {len(moments)}", (rank - 1) / len(moments))
        facecam = None
        res = None
        for attempt in (1, 2):
            try:
                md = media()
                # «9:16 вертикальный» со стрима 16:9: если в кадре есть вебка стримера — сразу ставим
                # игру и лицо друг над другом (как в типичных шортсах), иначе — обычный вертикальный
                auto_cam = (ropts.get("format") == "vertical" and (md.get("width") or 0) > (md.get("height") or 0)
                            and getattr(cfg, "auto_facecam", True))
                if (opts.get("format") == "facecam" or auto_cam) and facecam is None:
                    from .facecam import detect_facecam
                    log(f"Ищу камеру стримера в клипе {rank}…")
                    try:
                        facecam = detect_facecam(md, m.start, m.end, md["width"], md["height"]) or {}
                    except Cancelled:
                        raise
                    except Exception as fe:
                        log(f"Поиск камеры не удался ({str(fe)[:80]})")
                        facecam = {}
                    if facecam and facecam.get("rect") and opts.get("format") != "facecam":
                        opts["format"] = "facecam"
                        log(f"Клип {rank}: нашла камеру стримера — ставлю игру и лицо друг над другом")
                    if not facecam:
                        log(f"В клипе {rank} камеру не нашёл — делаю обычный вертикальный")
                        try:
                            from .facecam import detect_game_box
                            gb = detect_game_box(md, m.start, m.end, md["width"], md["height"])
                            facecam = {"game_box": gb} if gb else {}
                        except Cancelled:
                            raise
                        except Exception:
                            facecam = {}
                res = render_clip(md, m.start, m.end, out, opts, words, m.peak, facecam or None)
                vprep = getattr(cfg, "voice_prep", None)
                if vprep:  # своя фраза голосом в нужную секунду
                    from .voiceline import apply as _vl_apply
                    _vl_apply(out, vprep)
                    if vprep.get("pause"):
                        res["duration"] = res["duration"] + vprep["dur"]
                break
            except Cancelled:
                raise
            except Exception as e:
                if attempt == 2:
                    log(f"Пропускаю клип {rank}: {str(e)[:150]}")
                else:
                    log(f"Клип {rank} не получился ({str(e)[:100]}) — пробую ещё раз")
                    if remote:
                        try:
                            refresh()
                        except Exception:
                            pass
        if res is None:
            try:
                os.remove(out)
            except OSError:
                pass
            continue
        words_file = None
        if words:
            from .utils import service_dir
            words_file = os.path.join(service_dir(out_dir), name + ".words.json")
            with open(words_file, "w", encoding="utf-8") as f:
                json.dump(words, f, ensure_ascii=False)
        thumb = make_thumbnail(out, os.path.join(out_dir, name + ".jpg"), res.get("peak"))
        opts_saved = dict(opts)
        if facecam:
            opts_saved["facecam"] = facecam
        clip = {
            "rank": rank, "file": out, "start": round(m.start, 2), "end": round(m.end, 2),
            "peak": round(m.peak, 2), "duration": round(res["duration"], 2),
            "timestamp": fmt_ts(m.start), "score": round(m.score, 2), "llm_score": m.llm_score,
            "title": m.title, "hook": opts.get("hook", ""), "why": m.llm_reason or ", ".join(m.reasons),
            "transcript": m.transcript, "source_link": source_link(info, m.start), "source": src_ref,
            "opts": opts_saved, "format": res["format"], "words_file": words_file, "thumb": thumb,
            "lang": cfg.language, "whisper": cfg.whisper_model,
        }
        cmaker = getattr(cfg, "caption_maker", None)
        vtitle = (report.get("video") or {}).get("title") or ""
        if cmaker:  # заголовок, описание, хэштеги по словам именно этого отрывка
            try:
                clip["caption"] = cmaker(clip, 1, vtitle)
            except Cancelled:
                raise
            except Exception as ce:
                log(f"Подпись к клипу {rank} не получилась ({str(ce)[:80]})")
        report["clips"].append(clip)
        save_report()
        if on_clip:
            on_clip(clip)

        # вариации одного момента: свой хук, концовка, субтитры, цвет, скорость, старт… (как в «Реакция + геймплей»)
        vmaker = getattr(cfg, "variant_maker", None)
        vopts = []
        if vmaker:
            try:
                vopts = vmaker(opts, words, rank) or []
            except Cancelled:
                raise
            except Exception as ve:
                log(f"Вариации для клипа {rank} не придумались ({str(ve)[:100]})")
        for k, vo in enumerate(vopts, 2):
            o2 = dict(opts)
            o2.update(vo)
            ts = float(o2.pop("trim_start", 0) or 0)
            te = float(o2.pop("trim_end", 0) or 0)
            mdur = float(m.end - m.start)
            if mdur - ts - te < max(3.0, mdur * 0.8):
                ts = te = 0.0
            vname = f"{name}_v{k:02d}"
            vdir = os.path.join(out_dir, name)  # вариации момента — в папке с тем же именем, что и сам клип
            os.makedirs(vdir, exist_ok=True)
            vout = os.path.join(vdir, vname + ".mp4")
            log(f"Клип {rank} из {len(moments)}: вариация {k} из {len(vopts) + 1}",
                (rank - 1 + (k - 1) / (len(vopts) + 1)) / len(moments))
            try:
                r2 = render_clip(media(), m.start + ts, m.end - te, vout, o2, words, m.peak, facecam or None)
                vprep = getattr(cfg, "voice_prep", None)
                if vprep:
                    from .voiceline import apply as _vl_apply
                    _vl_apply(vout, vprep)
                    if vprep.get("pause"):
                        r2["duration"] = r2["duration"] + vprep["dur"]
                thumb2 = make_thumbnail(vout, os.path.join(vdir, vname + ".jpg"), r2.get("peak"))
                o2s = dict(o2)
                if facecam:
                    o2s["facecam"] = facecam
                clip2 = dict(clip, file=vout, thumb=thumb2, duration=round(r2["duration"], 2), format=r2["format"],
                             hook=o2.get("hook", ""), opts=o2s, variant=k,
                             title=((m.title or "Момент") + f" · вариант {k}"))
                if cmaker:
                    try:
                        clip2["caption"] = cmaker(clip, k, vtitle)
                    except Exception:
                        clip2.pop("caption", None)
                report["clips"].append(clip2)
                save_report()
                if on_clip:
                    on_clip(clip2)
            except Cancelled:
                raise
            except Exception as e2:
                log(f"Клип {rank}, вариация {k} не получилась ({str(e2)[:120]})")
                try:
                    os.remove(vout)
                except OSError:
                    pass

    save_report()
    log(f"Готово! Клипов: {len(report['clips'])} → {out_dir}")
    report["out_dir"] = out_dir
    return report
