#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MIDI 优化器：还原力度动态 + 轨道角色命名 + 通道分离。

只改这几件事，音符时间/音高/数量一律不动：
  1. 力度重做（原来常常全是 96/127，听着死板）——按角色基准 + 16 分音符位置 + 原曲偏差
  2. 轨道识别角色（主旋律 / 副旋律 / 伴奏和声 / 贝斯 / 合成铺底 / 鼓组）并改名
  3. 每个轨道独立通道，鼓组固定通道 9
  4. 音色（program）保持原样，不擅自换乐器

不做：不转 NBS、不渲染音频、不加声像 CC。
"""
import os
import sys
from collections import Counter, defaultdict

try:
    import mido
except ImportError:
    sys.exit('需要 mido:  pip install mido')

# ------------------------------------------------------------------ GM 名称
# program -> 中文音色族名（用于轨道命名，如 "主旋律·钢琴 1"）
PROG_NAME = {
    0: '钢琴', 1: '钢琴', 2: '钢琴', 3: '钢琴', 4: '电钢', 5: '电钢', 6: '电钢', 7: '电钢',
    8: '钢片琴', 9: '钟琴', 10: '音乐盒', 11: '颤音琴', 12: '马林巴', 13: '木琴',
    14: '管钟', 15: '风铃', 16: '音叉', 17: '锤击', 18: '合成鼓', 19: '风琴',
    20: '簧风琴', 21: '手风琴', 22: '口琴', 23: '探戈手风琴', 24: '尼龙吉他',
    25: '吉他', 26: '吉他', 27: '吉他', 28: '吉他', 29: '吉他', 30: '吉他', 31: '吉他',
    32: '贝斯', 33: '贝斯', 34: '贝斯', 35: '贝斯', 36: '贝斯', 37: '贝斯', 38: '合成贝斯',
    39: '合成贝斯', 40: '弦乐', 41: '弦乐', 42: '弦乐', 43: '弦乐', 44: '弦乐', 45: '弦乐',
    46: '拨弦', 47: '竖琴', 48: '合奏', 49: '合奏', 50: '弦乐', 51: '合成弦乐',
    52: '合唱', 53: '人声', 54: '人声合成', 55: '铜管', 56: '小号', 57: '长号',
    58: '大号', 59: '闷音小号', 60: '圆号', 61: '铜管', 62: '铜管', 63: '铜管',
    64: '管乐', 65: '萨克斯', 66: '萨克斯', 67: '管乐', 68: '管乐', 69: '管乐',
    70: '管乐', 71: '单簧管', 72: '管乐', 73: '管乐', 74: '管乐', 75: '管乐',
    76: '管乐', 77: '管乐', 78: '管乐', 79: '管乐', 80: '合成主音', 81: '合成主音',
    82: '合成主音', 83: '合成主音', 84: '合成主音', 85: '合成主音', 86: '合成主音',
    87: '合成主音', 88: '合成铺底', 89: '合成铺底', 90: '合成铺底', 91: '合成铺底',
    92: '合成铺底', 93: '合成铺底', 94: '合成铺底', 95: '合成铺底', 96: '合成效果',
    97: '合成效果', 98: '合成效果', 99: '合成效果', 100: '合成效果', 101: '合成效果',
    102: '合成效果', 103: '合成效果', 104: '拨弦', 105: '班卓', 106: '日本筝',
    107: '拨弦', 108: '拨弦', 109: '风笛', 110: '民间乐器', 111: '民间乐器',
    112: '铃铛', 113: '打击乐', 114: '钢鼓', 115: '木鱼', 116: '太鼓', 117: '鼓',
    118: '鼓', 119: '军鼓', 120: '镲', 121: '风笛', 122: '笛', 123: '笛', 124: '口哨',
    125: '陶笛', 126: '合成效果', 127: '效果',
}

# 16 分音符位置 -> 力度加成（强拍重，弱拍轻）
POS_BONUS = {0: 13, 2: 5, 4: 9, 6: 5, 8: 9, 10: 5, 12: 9, 14: 5}

# 角色 -> 基准力度
ROLE_BASE = {
    'melody': 100,
    'sub': 96,
    'accomp': 88,
    'bass': 92,
    'pad': 84,
}

# GM 鼓组音高 -> 基准力度
DRUM_BASE = {
    35: 112, 36: 112,              # 底鼓
    38: 108, 40: 108,              # 军鼓 / 电军鼓
    37: 88, 39: 96, 56: 100, 57: 116, 59: 96, 58: 100, 52: 92, 53: 96,
    41: 104, 43: 100, 45: 98, 47: 96, 48: 100, 50: 100,   # 嗵鼓
    42: 72, 44: 66,                 # 踩镲
    46: 86, 51: 84, 49: 116, 55: 112,   # 开镲 / 吊镲 / 叮叮镲
    54: 88, 69: 76, 70: 76, 73: 76, 74: 76, 75: 80, 76: 80, 77: 80, 78: 80, 79: 80,
    80: 84, 81: 92, 82: 92, 62: 98, 63: 98, 60: 98, 61: 98,
    64: 92, 65: 92, 66: 92, 67: 92, 68: 76,
}
DRUM_CHANNEL = 9


# ------------------------------------------------------------------ 读入
def parse_track(track):
    """返回 (notes, program, extras)。

    notes  = [(start, end, vel, pitch), ...]
    extras = [(tick, msg), ...]  需要原样保留的控制器/弯音事件
    """
    tick = 0
    on = defaultdict(list)
    notes = []
    extras = []
    program = None
    for msg in track:
        tick += msg.time
        if msg.type == 'note_on' and msg.velocity > 0:
            on[(msg.channel, msg.note)].append((tick, msg.velocity))
        elif msg.type in ('note_off',) or (msg.type == 'note_on' and msg.velocity == 0):
            key = (msg.channel, msg.note)
            q = on.get(key)
            if q:
                st, v = q.pop(0)
                notes.append([st, max(tick, st + 1), v, msg.note])
        elif msg.type == 'program_change':
            if program is None:
                program = msg.program
        elif msg.type in ('control_change', 'pitchwheel', 'aftertouch', 'polytouch'):
            extras.append((tick, msg))
    # 收尾：有些文件最后几个音没有 note_off（坏 MIDI），按最后一帧补齐
    for key, q in on.items():
        for st, v in q:
            notes.append([st, max(tick, st + 1), v, key[1]])
    notes.sort()
    return notes, program, extras


def channels_of(track):
    return sorted({m.channel for m in track if hasattr(m, 'channel')})


def detect_bpm(mid):
    for t in mid.tracks:
        for msg in t:
            if msg.type == 'set_tempo':
                return 60e6 / msg.tempo
    return 120.0


# ------------------------------------------------------------------ 角色判定
def avg_top(notes):
    top = defaultdict(int)
    for st, en, v, p in notes:
        top[st] = max(top[st], p)
    return sum(top.values()) / max(1, len(top))


def polyphony(notes):
    groups = Counter(st for st, en, v, p in notes)
    return sum(groups.values()) / max(1, len(groups))


# 严格 GM 打击乐音高集合：只有落在这里面才可能是鼓
DRUM_KEYS = {27, 28, 29, 30, 31,                   # 合成打击
             32, 33, 34, 35, 36, 37, 38, 39, 40,   # 底鼓 / 军鼓
             41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57,
             58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73,
             74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87}


def is_drums(track, chans, notes, tpb=0):
    """鼓组判定。

    主判据是 MIDI 通道 9（GM 打击乐通道）。
    次判据只用于「把打击乐错写到旋律通道」的老游戏 rip：
    音域极窄（≤3 个半音）+ 音符很多 + 音长极短。普通旋律轨不会同时满足这三条。
    """
    if not notes:
        return False
    if DRUM_CHANNEL in chans:
        return True
    if len(notes) < 60 or tpb <= 0:
        return False
    pitch_set = {n[3] for n in notes}
    if max(pitch_set) - min(pitch_set) > 3:
        return False
    avgdur = sum(n[1] - n[0] for n in notes) / len(notes)
    return avgdur <= tpb / 8.0 and polyphony(notes) < 2.0


def classify(tracks):
    """给每个有音符的轨道定角色。tracks = [{idx, notes, prog, chans, name}]"""
    scored = []
    for t in tracks:
        if t['drums']:
            t['role'] = 'drums'
            continue
        top = avg_top(t['notes'])
        poly = polyphony(t['notes'])
        avgdur = sum(en - st for st, en, v, p in t['notes']) / len(t['notes'])
        scored.append((t, top, poly, avgdur))

    used = set()

    # 主旋律：音高最高、同时发声少、音符数不太夸张
    maxn = max((len(x[0]['notes']) for x in scored), default=1)

    def melody_score(item):
        t, top, poly, avgdur = item
        # 音高为主；音符数占比做加分（避免把 18 个音的弦乐点缀当成主旋律）；
        # 同时发声多、像柱式和弦的减分
        cover = len(t['notes']) / maxn
        return top * 0.6 + cover * 25.0 - poly * 6.0

    cand = [x for x in scored if x[0]['role'] is None]
    if cand:
        cand.sort(key=melody_score, reverse=True)
        mel = cand[0]
        mel[0]['role'] = 'melody'
        used.add(mel[0]['idx'])

        # 副旋律：必须是单声部线条（不是柱式和弦），音区在中高
        rest = [x for x in cand[1:] if x[1] > 60 and x[2] < 1.35]
        if rest and len(cand) >= 3:
            rest.sort(key=melody_score, reverse=True)
            rest[0][0]['role'] = 'sub'
            used.add(rest[0][0]['idx'])

    for t, top, poly, avgdur in scored:
        if t['role'] is not None:
            continue
        prog = t['prog'] if t['prog'] is not None else 0
        # 贝斯：要么本来就是贝斯音色，要么音区压得很低且单音
        if 32 <= prog <= 39 or (top < 44 and poly < 1.6):
            t['role'] = 'bass'
        # 铺底：合成长音（GM 88-95）+ 多层同时发声 + 音符长
        elif 88 <= prog <= 95 and poly >= 1.8:
            t['role'] = 'pad'
        else:
            t['role'] = 'accomp'
    return tracks


# ------------------------------------------------------------------ 力度重做
def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return 96
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def pos_bonus(tick, tpb):
    step = tpb / 4.0
    if step <= 0:
        return 0
    p = int(round((tick % (tpb * 4)) / step)) % 16
    return POS_BONUS.get(p, 0)


def redo_velocity(track, tpb, stats):
    notes = track['notes']
    orig = [n[2] for n in notes]
    med = median(orig) if orig else 96
    spread = max(1.0, (max(orig) - min(orig)) / 2.0) if orig else 1.0

    if track['role'] == 'drums':
        for n in notes:
            base = DRUM_BASE.get(n[3] % 128, 92)
            pb = pos_bonus(n[0], tpb)
            # 底鼓 / 军鼓强拍再加强
            if n[3] in (35, 36) and pb >= 9:
                pb += 5
            elif n[3] in (38, 40):
                pb += 2
            elif n[3] in (42, 44):
                pb = pb // 2
            v = base + pb + stats.get('drum_scale', 0)
            n[2] = int(max(40, min(127, v)))
        return

    base = ROLE_BASE.get(track['role'], 88)
    for n in notes:
        pb = pos_bonus(n[0], tpb)
        # 原曲动态压缩保留 ±8
        dev = (n[2] - med) / spread * 8.0
        dev = max(-8.0, min(8.0, dev))
        v = base + pb + dev
        n[2] = int(max(40, min(127, round(v))))


# ------------------------------------------------------------------ 命名
ROLE_CN = {'melody': '主旋律', 'sub': '副旋律', 'accomp': '伴奏和声',
           'bass': '贝斯', 'pad': '合成铺底', 'drums': '鼓组'}


def track_label(t):
    if t['role'] == 'drums':
        return '鼓组'
    role_cn = ROLE_CN[t['role']]
    progname = PROG_NAME.get(t['out_prog'], '乐器')
    # 「贝斯·贝斯」这种重复的只留角色名
    if progname == role_cn or progname in role_cn:
        return role_cn
    return '%s·%s' % (role_cn, progname)


# ------------------------------------------------------------------ 主流程
def optimize(path, out_path):
    mid = mido.MidiFile(path)
    tpb = mid.ticks_per_beat
    bpm = detect_bpm(mid)

    tracks = []
    for i, tr in enumerate(mid.tracks):
        notes, prog, extras = parse_track(tr)
        if not notes:
            continue
        chans = channels_of(tr)
        t = dict(idx=i, notes=notes, prog=prog, chans=chans, extras=extras,
                 name=(tr.name or '').strip(), role=None)
        t['drums'] = is_drums(tr, chans, notes, tpb)
        tracks.append(t)

    if not tracks:
        return None, '没有音符'

    classify(tracks)

    # 全局鼓组能量（原曲鼓力度整体偏低/偏高时做一点补偿）
    drum_tracks = [t for t in tracks if t['role'] == 'drums']
    drum_scale = 0
    if drum_tracks:
        dv = [n[2] for t in drum_tracks for n in t['notes']]
        m = median(dv)
        drum_scale = int(max(-10, min(10, (100 - m) * 0.25)))

    for t in tracks:
        redo_velocity(t, tpb, {'drum_scale': drum_scale})

    # ---- 通道分配：鼓组固定 9，其余占 0-15 里没被占的 ----
    taken = {DRUM_CHANNEL} if drum_tracks else set()
    for t in tracks:
        if t['role'] == 'drums':
            t['ch'] = DRUM_CHANNEL
            t['out_prog'] = t['prog'] if t['prog'] is not None else 0
            continue
        pref = t['chans'][0] if t['chans'] and t['chans'][0] != DRUM_CHANNEL else None
        if pref is not None and pref not in taken:
            ch = pref
        else:
            ch = next((c for c in range(16) if c != DRUM_CHANNEL and c not in taken), 0)
        taken.add(ch)
        t['ch'] = ch
        t['out_prog'] = t['prog'] if t['prog'] is not None else 0

    # ---- 新轨道 ----
    title = os.path.splitext(os.path.basename(path))[0]
    new = mido.MidiFile(type=1, ticks_per_beat=tpb, charset='utf-8')

    cond = mido.MidiTrack()
    cond.append(mido.MetaMessage('track_name', name=title + '（优化版）', time=0))
    # 完整保留速度/拍号/调号映射（绝对 tick 排序后重写，多个 set_tempo 不能丢）
    metas = []
    for tr in mid.tracks:
        tick = 0
        for msg in tr:
            tick += msg.time
            if msg.type in ('set_tempo', 'time_signature', 'key_signature'):
                metas.append((tick, msg.copy(time=0)))
    metas.sort(key=lambda x: x[0])
    last = 0
    for tick, msg in metas:
        cond.append(msg.copy(time=tick - last))
        last = tick
    new.tracks.append(cond)

    naming = Counter()
    for t in tracks:
        if t['role'] == 'drums':
            nm = '鼓组'
        else:
            nm = track_label(t)
        naming[nm] += 1
        nm = '%s %d' % (nm, naming[nm])

        mt = mido.MidiTrack()
        mt.append(mido.MetaMessage('track_name', name=nm, time=0))
        if t['role'] != 'drums' or t['prog'] is not None:
            mt.append(mido.Message('program_change', channel=t['ch'],
                                   program=t['out_prog'], time=0))

        events = []
        for st, en, v, p in t['notes']:
            events.append((st, 1, p, v, None))
            events.append((en, 0, p, 0, None))
        for etick, emsg in t['extras']:
            events.append((etick, 2, 0, 0, emsg))
        # 同一 tick：控制器先于音符
        events.sort(key=lambda e: (e[0], e[1]))

        last = 0
        for tick, kind, pitch, vel, emsg in events:
            delta = tick - last
            last = tick
            if kind == 2:
                m = emsg.copy(channel=t['ch'], time=delta)
                mt.append(m)
            elif kind == 1:
                mt.append(mido.Message('note_on', channel=t['ch'], note=pitch,
                                       velocity=vel, time=delta))
            else:
                mt.append(mido.Message('note_off', channel=t['ch'], note=pitch,
                                       velocity=0, time=delta))
        mt.append(mido.MetaMessage('end_of_track', time=0))
        new.tracks.append(mt)

    if out_path:
        new.save(out_path)

    # ---- 报告 ----
    rep = dict(title=title, bpm=round(bpm, 1), tpb=tpb,
               length=round(new.length, 1),
               tracks=[dict(name=n, role=t['role'], ch=t['ch'], prog=t['out_prog'],
                            n=len(t['notes']),
                            lo=min(x[3] for x in t['notes']),
                            hi=max(x[3] for x in t['notes']),
                            vmin=min(x[2] for x in t['notes']),
                            vmax=max(x[2] for x in t['notes']),
                            vavg=round(sum(x[2] for x in t['notes']) / len(t['notes']), 1))
                       for t, n in zip(tracks, [])] or [])
    # 重新按顺序生成名字（与上面一致）
    names = []
    cnt = Counter()
    for t in tracks:
        if t['role'] == 'drums':
            nm = '鼓组'
        else:
            nm = track_label(t)
        cnt[nm] += 1
        names.append('%s %d' % (nm, cnt[nm]))
    rep['tracks'] = [dict(name=nm, role=t['role'], ch=t['ch'], prog=t['out_prog'],
                          n=len(t['notes']),
                          lo=min(x[3] for x in t['notes']),
                          hi=max(x[3] for x in t['notes']),
                          vmin=min(x[2] for x in t['notes']),
                          vmax=max(x[2] for x in t['notes']),
                          vavg=round(sum(x[2] for x in t['notes']) / len(t['notes']), 1))
                     for t, nm in zip(tracks, names)]
    return rep, None


def main():
    if len(sys.argv) < 2:
        sys.exit('用法: python3 midi_optimize.py 输入.mid [-o 输出.mid]')
    src = sys.argv[1]
    out = sys.argv[sys.argv.index('-o') + 1] if '-o' in sys.argv else \
        os.path.splitext(src)[0] + '_优化.mid'
    rep, err = optimize(src, out)
    if err:
        print('%s: %s' % (src, err))
        return
    print('%s  速度%.0f  %d轨  %s' % (rep['title'], rep['bpm'], len(rep['tracks']), out))
    for t in rep['tracks']:
        print('  %-22s ch%-2d prog%-3d 音符%4d 音域%d-%d 力度%d-%d(%.0f)'
              % (t['name'], t['ch'], t['prog'], t['n'], t['lo'], t['hi'],
                 t['vmin'], t['vmax'], t['vavg']))


if __name__ == '__main__':
    main()
