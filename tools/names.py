"""Names: the game data keeps its Japanese, the text renderer shows English (tools/namedict.py).

Officers: SCENARIO/NOBU6SN1-6.BIN hold 18-byte records, family name [7] + given name [7]
(SJIS, NUL padded, <= 3 characters) + u16 person id + u16 flags, in three tables per file
(OFFICER_TABLES: the main table at 0x72d0, copied to the program at 0x8010a548; a small one
at 0x95f8 (women); a third of officers that appear later). The person id is the same person
in every scenario; some change name by era (木下/羽柴 秀吉). English does not fit 6 bytes, so
nothing is written there: a Japanese -> English dictionary in free RAM replaces names while
drawing.

Readings: the program's name pool (pointer table POOL_TABLE, 1,080 x "full name, spaces,
half-width kana reading") gives the game's reading of every full name. English spelling:
Hepburn **with macrons** (CLAUDE.md, 2026-12-22): from the game's reading, split into family /
given with the readings and English of the earlier projects (Ranseiki, Soutenroku: same
people, no macrons); where the game reads a name differently, the game wins.

tl/names/officers.json: one row per line, {"id": person id, "en": [family, given]} for the
name the person has in most scenarios/tables, plus "sN": [family, given] for scenario N (1-6)
where the Japanese differs; "full": English of the whole name when it is not "family given".

Other names (TABLES, same per-scenario blocks of the SN files; tl/names/<table>.json rows
{"id", "en", "sN"?, "full"?}: "en" is drawn, "full" = the long form where "en" is short):
castles (castle_fullname adds a type word from tl/progstr/tables.txt; castle_literals),
provinces, treasures, court titles (distinct titles). tl/names/extras.json: name strings of
the program (event people, the women's name pool; extras()). Proposals: init-tables
(Ranseiki/Soutenroku with macrons from their readings, Reppuuden's sized short forms).

  names.py export        script/names/officers.json (Japanese per scenario, reading, proposal)
  names.py init          write tl/names/officers.json proposals for ids it does not have yet
                         (notes on doubtful ones: notes/names_init.txt)
  names.py init-tables   write tl/names/<table>.json proposals (earlier projects + macrons)
  names.py check         validate tl/names against the disc
  names.py pairs         print the Japanese -> English pairs
  names.py find TEXT...  pairs whose Japanese or English contains TEXT
"""
import collections, json, os, re, struct, sys, unicodedata

sys.path.insert(0, os.path.dirname(__file__))
import iso, pixfont, setup

SCEN = ['SCENARIO/NOBU6SN%d.BIN' % n for n in range(1, 7)]
REC = 18
# (file offset of the first record) per scenario 1-6: main, women, later officers
OFFICER_TABLES = {1: (0x72d0, 0x95f8, 0x11fa4), 2: (0x72d0, 0x95f8, 0xdb98), 3: (0x72d0, 0x95f8, 0xbf28),
                  4: (0x72d0, 0x95f8, 0xb784), 5: (0x72d0, 0x95f8, 0xff08), 6: (0x72d0, 0x95f8, 0xd074)}
POOL_TABLE, POOL_N = 0x8010fcb0, 1080
EXE_BASE = 0x80010000 - 0x800
TL_NAMES = os.path.join(setup.TL, 'names')
SCRIPT_NAMES = os.path.join(setup.SCRIPT, 'names')
PROJECTS = os.path.expanduser('~/Projects')
NOTES = os.path.join(setup.ROOT, 'notes', 'names_init.txt')


# ---------------------------------------------------------------- Japanese bytes <-> str

def is_lead(c):
    return 0x81 <= c <= 0x9F or 0xE0 <= c <= 0xFC


def jp(b):
    """SJIS bytes -> str; codes cp932 does not know (gaiji 0xec8c-0xec8f) as [xxxx]"""
    out, i = '', 0
    while i < len(b):
        if is_lead(b[i]) and i + 1 < len(b):
            try:
                out += b[i:i + 2].decode('cp932')
            except UnicodeDecodeError:
                out += '[%s]' % b[i:i + 2].hex()
            i += 2
        else:
            out += b[i:i + 1].decode('cp932', 'replace')
            i += 1
    return out


def jb(s):
    """inverse of jp()"""
    out = bytearray()
    for part in re.split(r'(\[[0-9a-f]{4}\])', s):
        if re.fullmatch(r'\[[0-9a-f]{4}\]', part):
            out += bytes.fromhex(part[1:5])
        else:
            for c in part:              # English macron letters (literal place entries): font bytes
                out += bytes([pixfont.EXTRA[c]]) if c in pixfont.EXTRA else c.encode('cp932')
    return bytes(out)


def field(b):
    return jp(b.split(b'\0')[0])


# ---------------------------------------------------------------- disc data

def _name_ok(f):
    if f[-1]:
        return False
    s = f.split(b'\0')[0]
    return len(s) >= 2 and not len(s) % 2 and all(is_lead(s[i]) for i in range(0, len(s), 2))


def scenario_officers(data, n):
    """[(table, person id, (family, given))] of scenario n (1-6)"""
    out = []
    for t, base in enumerate(OFFICER_TABLES[n]):
        p = base
        while p + REC <= len(data) and _name_ok(data[p:p + 7]) and _name_ok(data[p + 7:p + 14]):
            out.append((t, struct.unpack_from('<H', data, p + 14)[0], (field(data[p:p + 7]), field(data[p + 7:p + 14]))))
            p += REC
    return out


def pool(exe):
    """{full name: reading (katakana)} of the program's name pool"""
    out = {}
    for i in range(POOL_N):
        p = struct.unpack_from('<I', exe, POOL_TABLE - EXE_BASE + 4 * i)[0] - EXE_BASE
        s = exe[p:exe.index(b'\0', p)]
        name, _, reading = s.partition(b' ')
        out[jp(name)] = unicodedata.normalize('NFKC', reading.strip().decode('cp932'))
    return out


def officers(disc, recs=None):
    """{person id: (top (family, given), {scenario: (family, given)} where it differs)}"""
    seen = collections.defaultdict(dict)
    for n, path in enumerate(SCEN, 1):
        for t, pid, name in scenario_officers(disc.file(path, recs), n):
            seen[pid].setdefault(n, name)
    out = {}
    for pid, by in sorted(seen.items()):
        top = collections.Counter(by.values()).most_common(1)[0][0]
        out[pid] = (top, {n: v for n, v in by.items() if v != top})
    return out


def readings(disc, recs=None):
    return pool(disc.file(iso.EXE_NAME, recs))


# Other name tables: one block per scenario file at TABLE_BASE[n] (the program copies each
# table into its .data; the program's own init copy = scenario 1). (offset from the base,
# record size, count, name offset in the record, name field size)
TABLE_BASE = {1: 0x14b32, 2: 0xf146, 3: 0xcbb2, 4: 0xc19a, 5: 0x1201a, 6: 0xe28e}
TABLES = {
    'castles': (0, 38, 214, 2, 10),            # program 0x8012c7f0; 29 rows differ by scenario
    'provinces': (0x3d50, 26, 74, 2, 8),       # 0x80117118
    'treasures': (0x44d2, 20, 120, 4, 12),     # 0x801145c8 (tea utensils)
    'courttitles': (0x4e32, 18, 250, 4, 12),   # 0x80115f3c (holder slots: titles repeat)
}
UNIQUE = {'courttitles'}
# widest English per table (px): the castle list cell (所領, 96 px; the type word is dropped
# when it does not fit, castle_literals), the name fields' Japanese width elsewhere (to be
# confirmed per screen in the emulator pass)
TABLE_PX = {'castles': 96, 'provinces': 64, 'treasures': 96, 'courttitles': 96}


def table(disc, name, recs=None):
    """[(default Japanese, {scenario: Japanese} where it differs)] per row"""
    off, size, n, no, fl = TABLES[name]
    data = {k: disc.file(path, recs) for k, path in enumerate(SCEN, 1)}
    out = []
    for i in range(n):
        by = {k: field(d[TABLE_BASE[k] + off + size * i + no:][:fl]) for k, d in data.items()}
        top = collections.Counter(by.values()).most_common(1)[0][0]
        out.append((top, {k: v for k, v in by.items() if v != top}))
    if name in UNIQUE:                         # rows = distinct names (no scenario differences)
        out = [(j, {}) for j in dict.fromkeys(t for t, _ in out)]
    return out


def exe_string(exe, va):
    p = va - EXE_BASE
    return jp(exe[p:exe.index(b'\0', p)])


def extras(disc, recs=None):
    """[(row, [japanese part, ...])] of tl/names/extras.json: name strings of the program
    (event people as family + given strings, the women's given-name pool, places), rows
    {"va": [hex address, ...], "en": [english, ...], "full"?, "kind"?: "place"}; one
    address = a given name (or a place), two = family + given. tl/progstr keeps their
    Japanese ("-" in tl/progstr/names.txt)."""
    exe = disc.file(iso.EXE_NAME, recs)
    return [(r, [exe_string(exe, int(v, 16)) for v in r['va']]) for r in load('extras')]


def extra_pairs(disc, recs=None):
    out = []
    for r, parts in extras(disc, recs):
        en = r['en']
        if len(parts) == 2:
            out.append((parts[0] + parts[1], r.get('full') or '%s %s' % tuple(en), 0))
        out += [(j, e, 1) for j, e in zip(parts, en)]
    return out


def table_pairs(disc, recs=None):
    """([(japanese, english, tier)], [missing]) of the TABLES (castles tier 1: a family or
    province of the same name keeps the bare key, see castle_literals); tl rows {"id", "en", "sN"?,
    "full"?}: "en" is drawn, "full" is the long form for reference"""
    out, missing = [], []
    for name in TABLES:
        rows = {r['id']: r for r in load(name)}
        for i, (top, diff) in enumerate(table(disc, name, recs)):
            r = rows.get(i, {})
            for k, j in [(None, top)] + sorted(diff.items()):
                e = r.get('en') if k is None else r.get('s%d' % k)
                if not j:
                    continue
                if e:
                    out.append((j, e, 1 if name == 'castles' else 0))
                else:
                    missing.append('%s %d%s %s' % (name, i, '' if k is None else ' s%d' % k, j))
    return out, missing


# ---------------------------------------------------------------- tl files

def load(name):
    path = os.path.join(TL_NAMES, name + '.json')
    if not os.path.exists(path):
        return []
    return json.load(open(path, encoding='utf-8'))


def dump_rows(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write('[\n' + ',\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n]\n')


def row_names(jpn, row):
    """[(japanese (family, given), english [family, given], full or None)] of one tl row"""
    top, diff = jpn
    out = [(top, row['en'], row.get('full'))]
    for k, n in sorted(diff.items()):
        e = row.get('s%d' % k)
        if e:
            out.append((n, e[:2], e[2] if len(e) > 2 else None))
    return out


def officer_pairs(jpn, rows):
    """[(japanese, english, tier)]: full name (tier 0: must agree), family and given name
    alone (tier 1: on a conflict the most common English wins; tools/namedict.py stores
    the full names that do not compose as whole entries)"""
    out = []
    for r in rows:
        if r['id'] not in jpn:
            continue
        for (fam, giv), (efam, egiv), full in row_names(jpn[r['id']], r):
            out.append((fam + giv, full or ('%s %s' % (efam, egiv)).strip(), 0))
            if not full or r.get('parts'):
                out.append((fam, efam, 1))
                out.append((giv, egiv, 1))
    return [(j, e, t) for j, e, t in out if j and e]


POOL_WOMEN = (0x8015bb08, 0x8015bc94)    # the women's one-kanji given-name pool (extras.json rows)
HIME = '姫'
PRINCESS = 'Princess '


def princess_pairs(disc, recs, rows):
    """[(given + 姫, "Princess " + English given)]: the person name function writes a woman's
    name as given name + 姫 (tools/uipatch.py keeps the Japanese 姫), drawn through the
    dictionary as one key (a one-kanji given name alone never matches)"""
    have = {r['id']: r for r in rows}
    women = set()
    for n, path in enumerate(SCEN, 1):
        women |= {pid for t, pid, _ in scenario_officers(disc.file(path, recs), n) if t == 1}
    jpn = officers(disc, recs)
    out = []
    for pid in sorted(women):
        if pid in jpn and pid in have:
            for (fam, giv), (efam, egiv), full in row_names(jpn[pid], have[pid]):
                if giv and egiv:
                    out.append((giv + HIME, PRINCESS + egiv))
    for r, parts in extras(disc, recs):
        if len(parts) == 1 and POOL_WOMEN[0] <= int(r['va'][0], 16) < POOL_WOMEN[1]:
            out.append((parts[0] + HIME, PRINCESS + r['en'][0]))
    return out


# The officer directory draws the names of the program's reading table (POOL_TABLE), which spells some of
# them unlike the scenario files (ordinary kanji for the gaiji 宗我部, other characters): issue #8.
# (family, given or None, scenario family, scenario given)
POOL_SPELLINGS = [('長宗我部', None, '[ec8c][ec8d][ec8e]', None), ('香宗我部', None, '[ec8f][ec8d][ec8e]', None),
                  ('仁賀保', '拳誠', '仁賀保', '挙誠'), ('本田', '兼親', '本田', '薫親')]


def pool_pairs(out):
    """the table's spellings with the English of the scenario spelling"""
    new = {}
    for fam, giv, sfam, sgiv in POOL_SPELLINGS:
        if giv is None:
            new[fam] = out[sfam]
        else:
            new[fam + giv] = '%s %s' % (out[sfam], out[sgiv])
    return new


def pairs(disc, recs=None, quiet=True):
    """{japanese str: english str}; raises ValueError on conflicts and missing rows."""
    jpn = officers(disc, recs)
    rows = load('officers')
    errs, soft = [], []
    have = {r['id']: r for r in rows}
    for i, (top, diff) in jpn.items():
        if i not in have:
            errs.append('officers: no English for %d %s%s' % (i, *top))
            continue
        for k in diff:
            if 's%d' % k not in have[i]:
                errs.append('officers: no English for %d s%d %s%s' % (i, k, *diff[k]))
    cand = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    tabs, missing = table_pairs(disc, recs)
    for j, e, t in officer_pairs(jpn, rows) + tabs + extra_pairs(disc, recs):
        if not e.strip() or any(c not in ENGLISH_OK for c in e):
            errs.append('officers: bad English for %s: %r' % (j, e))
        cand[j][t][e] += 1
    out = {}
    for j, tiers in cand.items():
        t = min(tiers)
        c = tiers[t].most_common()
        if len(c) > 1:
            if t == 0:
                errs.append('conflict: %s = %s' % (j, ' / '.join(e for e, _ in c)))
            else:
                soft.append('%s: %s kept, %s whole names' % (j, c[0][0], ', '.join(e for e, _ in c[1:])))
        out[j] = c[0][0]
    castle_literals(disc, recs, out)
    for j, e in pool_pairs(out).items():
        out.setdefault(j, e)
    for j, e in princess_pairs(disc, recs, rows):
        out.setdefault(j, e)
    if errs:
        raise ValueError('\n'.join(errs))
    if not quiet and soft:
        print('%d name parts with several readings:\n  %s' % (len(soft), '\n  '.join(soft)))
    if not quiet:
        import progstr
        for name, lim in TABLE_PX.items():
            for r in load(name):
                for k, e in r.items():
                    if (k == 'en' or re.fullmatch(r's\d', k)) and progstr.px(e) > lim:
                        print('%s %d %s: %r is %d px > %d (short form in "en", long one in "full")'
                              % (name, r['id'], k, e, progstr.px(e), lim))
    if not quiet and missing:
        print('%d table names without English (drawn in Japanese):\n  %s' % (len(missing), '\n  '.join(missing)))
    return out


# the castle type words drawn after a castle name (tl/progstr/tables.txt, English with its space)
# (castle_fullname 0x80085c7c: name + 御坊/寺/御所/館/城 by type flag, or no word)
CASTLE_TYPES = [0x8015c1b8, 0x8015c1c0, 0x8015c1c4, 0x8015c1cc, 0x8015c1d0]
CASTLE_PX = 96          # castle list cell (所領): name + type word wider than this drops the word
# type words the scenario loader strips from a castle name in RAM (seen: 室町御所 -> 室町 + 御所)
STRIPPED = {0x8015c1b8: '御坊', 0x8015c1c4: '御所'}


def castle_literals(disc, recs, out):
    """castle names that do not match alone (one kanji; a family or province name of the
    same Japanese took the bare key) as literal "name + type word" entries"""
    import progstr
    tl = progstr.load_tl()
    sufs = {va: tl['PROG:%08x' % va] for va in CASTLE_TYPES if tl.get('PROG:%08x' % va, '-') != '-'}
    rows = {r['id']: r for r in load('castles')}
    for i, (top, diff) in enumerate(table(disc, 'castles', recs)):
        r = rows.get(i, {})
        for k, j in [(None, top)] + sorted(diff.items()):
            e = r.get('en') if k is None else r.get('s%d' % k)
            for suf in sufs.values() if e else ():
                if progstr.px(e + suf) > CASTLE_PX:      # too wide with the type word: name only
                    out[j + suf] = e
                elif len(j) == 1 or j in NOT_ALONE or out.get(j) != e:
                    out[j + suf] = e + suf
            for va, word in STRIPPED.items():         # 室町御所: RAM name 室町 + type word 御所
                suf = sufs.get(va)
                if e and suf and j.endswith(word) and len(j) > len(word):
                    out[j[:-len(word)] + suf] = e if e.endswith(suf.strip()) else e + suf


MACRONS = 'ōūāēīŌŪĀ'
ENGLISH_OK = set(map(chr, range(0x20, 0x7F))) | set(MACRONS)
# name parts that are also common words in the game's text: they match only inside a full name
NOT_ALONE = {'政治', '忠義', '勝利', '本城', '一存', '正直', '長持', '長時', '留守'}   # notes/namehits.txt
# one-kanji names that never occur as a word in the script: matched anywhere
ALONE_OK = set()


def compose_sets(disc, recs=None):
    """(family names, given names) that tools/namedict.py may join as "Family Given"."""
    jpn = officers(disc, recs)
    fam, giv = set(), set()
    for r in load('officers'):
        if r['id'] not in jpn:
            continue
        for (f, g), _, full in row_names(jpn[r['id']], r):
            if not full:
                fam.add(f)
                giv.add(g)
    for r, parts in extras(disc, recs):
        if len(parts) == 2 and not r.get('full'):
            fam.add(parts[0])
            giv.add(parts[1])
        elif len(parts) == 1 and r.get('kind') != 'place':
            giv.add(parts[0])
    fam |= {f for f, g, _, _ in POOL_SPELLINGS if g is None}
    return fam, giv


# ---------------------------------------------------------------- proposals (dev only)

KANA = {
    'きゃ': 'kya', 'きゅ': 'kyu', 'きょ': 'kyo', 'しゃ': 'sha', 'しゅ': 'shu', 'しょ': 'sho',
    'ちゃ': 'cha', 'ちゅ': 'chu', 'ちょ': 'cho', 'にゃ': 'nya', 'にゅ': 'nyu', 'にょ': 'nyo',
    'ひゃ': 'hya', 'ひゅ': 'hyu', 'ひょ': 'hyo', 'みゃ': 'mya', 'みゅ': 'myu', 'みょ': 'myo',
    'りゃ': 'rya', 'りゅ': 'ryu', 'りょ': 'ryo', 'ぎゃ': 'gya', 'ぎゅ': 'gyu', 'ぎょ': 'gyo',
    'じゃ': 'ja', 'じゅ': 'ju', 'じょ': 'jo', 'ぢゃ': 'ja', 'ぢゅ': 'ju', 'ぢょ': 'jo',
    'びゃ': 'bya', 'びゅ': 'byu', 'びょ': 'byo', 'ぴゃ': 'pya', 'ぴゅ': 'pyu', 'ぴょ': 'pyo',
    'てぃ': 'ti', 'でぃ': 'di', 'ふぁ': 'fa', 'ふぃ': 'fi', 'ふぇ': 'fe', 'ふぉ': 'fo',
    'うぃ': 'wi', 'うぇ': 'we', 'うぉ': 'wo', 'しぇ': 'she', 'じぇ': 'je', 'ちぇ': 'che',
    'あ': 'a', 'い': 'i', 'う': 'u', 'え': 'e', 'お': 'o',
    'か': 'ka', 'き': 'ki', 'く': 'ku', 'け': 'ke', 'こ': 'ko',
    'さ': 'sa', 'し': 'shi', 'す': 'su', 'せ': 'se', 'そ': 'so',
    'た': 'ta', 'ち': 'chi', 'つ': 'tsu', 'て': 'te', 'と': 'to',
    'な': 'na', 'に': 'ni', 'ぬ': 'nu', 'ね': 'ne', 'の': 'no',
    'は': 'ha', 'ひ': 'hi', 'ふ': 'fu', 'へ': 'he', 'ほ': 'ho',
    'ま': 'ma', 'み': 'mi', 'む': 'mu', 'め': 'me', 'も': 'mo',
    'や': 'ya', 'ゆ': 'yu', 'よ': 'yo', 'ら': 'ra', 'り': 'ri', 'る': 'ru', 'れ': 're', 'ろ': 'ro',
    'わ': 'wa', 'ゐ': 'i', 'ゑ': 'e', 'を': 'o', 'ん': 'n', 'ゔ': 'vu',
    'が': 'ga', 'ぎ': 'gi', 'ぐ': 'gu', 'げ': 'ge', 'ご': 'go',
    'ざ': 'za', 'じ': 'ji', 'ず': 'zu', 'ぜ': 'ze', 'ぞ': 'zo',
    'だ': 'da', 'ぢ': 'ji', 'づ': 'zu', 'で': 'de', 'ど': 'do',
    'ば': 'ba', 'び': 'bi', 'ぶ': 'bu', 'べ': 'be', 'ぼ': 'bo',
    'ぱ': 'pa', 'ぴ': 'pi', 'ぷ': 'pu', 'ぺ': 'pe', 'ぽ': 'po',
    'ぁ': 'a', 'ぃ': 'i', 'ぅ': 'u', 'ぇ': 'e', 'ぉ': 'o',
}
LONG = {'o': 'ō', 'u': 'ū'}


def hiragana(s):
    s = unicodedata.normalize('NFKC', s)
    return ''.join(chr(ord(c) - 0x60) if 'ァ' <= c <= 'ヶ' else c for c in s)


def syllables(kana):
    out, i = [], 0
    while i < len(kana):
        if kana[i] == 'っ' and i + 1 < len(kana):
            nxt = KANA.get(kana[i + 1:i + 3]) or KANA.get(kana[i + 1], '')
            out.append('t' if nxt.startswith('ch') else nxt[:1])
            i += 1
        elif kana[i:i + 2] in KANA:
            out.append(KANA[kana[i:i + 2]])
            i += 2
        elif kana[i] == 'ー':
            out.append('-')
            i += 1
        else:
            out.append(KANA.get(kana[i], kana[i]))
            i += 1
    return out


def romaji(kana, given=False):
    """Hepburn with macrons: おう/おお -> ō, うう -> ū (Inoue, -uemon, Kazuuji keep their u;
    same rules as the Soutenroku/Reppuuden romaji, which dropped the long vowel)"""
    syl = syllables(hiragana(kana))
    out = ''
    for j, s in enumerate(syl):
        nxt = syl[j + 1] if j + 1 < len(syl) else ''
        prev = out[-1:]
        rest = ''.join(syl[j + 1:])
        if s == '-' and prev in LONG:
            out = out[:-1] + LONG[prev]
            continue
        if s == 'u' and prev in ('o', 'u'):
            keep = (prev == 'o' and nxt[:1] == 'e' and not rest.startswith('emon')
                    or prev == 'u' and syl[j - 1] == 'tsu'          # 松浦 Matsuura
                    or given and prev == 'u' and rest == 'ji' and 'y' not in out[-3:]
                    and out[-3:] not in ('shu', 'chu') and out[-2:] != 'ju')
            if not keep:
                out = out[:-1] + LONG[prev]
                continue
        if s == 'e' and prev == 'e' and syl[j - 1] in ('be', 'he', 'pe'):     # 兵衛 べえ: Kanbei
            out += 'i'
            continue
        if s == 'o' and prev == 'o' and not (given and j > 1):     # 友興 Tomooki
            out = out[:-1] + 'ō'
            continue
        out += s.replace('-', '')
    return out[:1].upper() + out[1:]


def squash(s):
    """letters only, no long vowels (Ōuchi = Ouchi = Oouchi, Kazuuji = Kazuji)"""
    s = unicodedata.normalize('NFKD', s.lower())
    s = re.sub(r'[^a-z]', '', s)
    return s.replace('ou', 'o').replace('oo', 'o').replace('uu', 'u')


def sources():
    """[(japanese (family, given), (reading family, reading given), [family, given])] from the
    earlier projects, Ranseiki first, then Soutenroku"""
    out = []
    for proj, name in (('nobunaga_ranseiki_puk_translation', 'persons'),
                       ('nobunaga_soutenroku_puk_translation', 'persons')):
        base = os.path.join(PROJECTS, proj)
        en = {r['id']: r for r in json.load(open(os.path.join(base, 'tl/names/%s.json' % name), encoding='utf-8'))}
        for r in json.load(open(os.path.join(base, 'script/names/%s.json' % name), encoding='utf-8')):
            e = en.get(r['id'])
            if not e or not r.get('reading'):
                continue
            out.append((tuple(r['jp'][:2]), tuple(r['reading'][:2]), list(e['en'][:2])))
            for k, n in r.get('jp_scen', {}).items():      # other names: English only, no reading
                if k in e and tuple(n[:2]) != tuple(r['jp'][:2]):
                    out.append((tuple(n[:2]), None, list(e[k][:2])))
    return out


VARIANTS = str.maketrans('蛎', '蠣')                 # kanji forms that differ between the games


class Proposer:
    def __init__(self):
        self.full = {}
        self.fam_read = collections.defaultdict(collections.Counter)
        self.fam_en = collections.defaultdict(collections.Counter)
        self.giv_read = collections.defaultdict(collections.Counter)
        for (f, g), rd, e in sources():
            if not rd:
                self.full.setdefault((f, g), (None, e))
                continue
            rf, rg = rd
            self.giv_read[g][hiragana(rg)] += 1
            self.full.setdefault((f, g), ((rf, rg), e))
            self.fam_read[f][hiragana(rf)] += 1
            self.fam_en[f][e[0]] += 1

    def split(self, name, reading, others):
        """(family kana, given kana) or None; others: {family: Counter(kana)} learned from this
        game's other people (family_readings), used last"""
        fam = name[0].translate(VARIANTS)
        k = hiragana(reading)
        for src in (self.fam_read.get(fam), self.giv_read.get(name[1].translate(VARIANTS)), others.get(name[0])):
            for r, _ in (src or collections.Counter()).most_common():
                if src is self.giv_read.get(name[1].translate(VARIANTS)):
                    if k.endswith(r) and len(r) < len(k):
                        return k[:-len(r)], r
                elif k.startswith(r) and len(r) < len(k):
                    return r, k[len(r):]
            if src is self.giv_read.get(name[1].translate(VARIANTS)):
                for e, _ in self.fam_en.get(fam, collections.Counter()).most_common():
                    for n in range(len(k) - 1, 0, -1):
                        if squash(romaji(k[:n])) == squash(e):
                            return k[:n], k[n:]
        return None

    def propose(self, name, reading, others):
        """([family, given], note)"""
        key = (name[0].translate(VARIANTS), name[1].translate(VARIANTS))
        src = self.full.get(key)
        if not reading:
            if src and src[0]:
                return [romaji(src[0][0]), romaji(src[0][1], True)], 'no reading: earlier projects'
            if src:
                return list(src[1]), 'no reading: earlier projects (no macrons)'
            return ['?', '?'], 'no reading, no source'
        sp = self.split(name, reading, others)
        if not sp:
            if src and src[0] and hiragana(reading) == hiragana(src[0][0] + src[0][1]):
                sp = hiragana(src[0][0]), hiragana(src[0][1])
            else:
                return [romaji(reading), ''], 'romaji, split by hand'
        en = [romaji(sp[0]), romaji(sp[1], True)]
        note = ''
        if src:
            if squash(en[0]) != squash(src[1][0]) or squash(en[1]) != squash(src[1][1]):
                note = 'earlier projects: %s %s' % tuple(src[1])
        return en, note


def family_readings(pr, jpn, reads):
    """{family: Counter(kana)}: the family readings of the people split with the earlier
    projects' readings (for the people of the same family the earlier projects lack)"""
    out = collections.defaultdict(collections.Counter)
    for pid, (top, diff) in jpn.items():
        for n in [top] + list(diff.values()):
            r = reads.get(n[0] + n[1])
            sp = r and pr.split(n, r, {})
            if sp:
                out[n[0]][sp[0]] += 1
    return out


def export(disc, recs=None):
    jpn = officers(disc, recs)
    reads = readings(disc, recs)
    pr = Proposer()
    others = family_readings(pr, jpn, reads)
    rows = []
    for pid, (top, diff) in jpn.items():
        r = {'id': pid, 'jp': list(top), 'reading': reads.get(top[0] + top[1], '')}
        r['proposal'], r['note'] = pr.propose(top, r['reading'], others)
        if diff:
            r['jp_scen'] = {'s%d' % k: list(v) for k, v in diff.items()}
            r['reading_scen'] = {'s%d' % k: reads.get(v[0] + v[1], '') for k, v in diff.items()}
        rows.append(r)
    path = os.path.join(SCRIPT_NAMES, 'officers.json')
    dump_rows(path, rows)
    return path, rows


TABLE_SOURCES = {'castles': ['castles'], 'provinces': ['provinces'], 'treasures': ['treasures'],
                 'courttitles': ['courttitles', 'offices']}


def table_sources(name):
    """{japanese: (english, short or None, reading or None)} of the earlier projects' tables
    (Ranseiki first, then Soutenroku)"""
    out = {}
    for proj in ('nobunaga_ranseiki_puk_translation', 'nobunaga_soutenroku_puk_translation'):
        for t in TABLE_SOURCES[name]:
            base = os.path.join(PROJECTS, proj)
            p = os.path.join(base, 'script/names/%s.json' % t)
            if not os.path.exists(p):
                continue
            en = {r['id']: r for r in json.load(open(os.path.join(base, 'tl/names/%s.json' % t), encoding='utf-8'))}
            for r in json.load(open(p, encoding='utf-8')):
                e = en.get(r['id'])
                if not e or not isinstance(e.get('en'), str):
                    continue
                one = lambda j: j[0] if isinstance(j, list) else j
                rd = r.get('reading')
                out.setdefault(one(r['jp']), (e['en'], e.get('short'), one(rd) if rd else None))
                for k, j in r.get('jp_scen', {}).items():
                    if isinstance(e.get(k), str):
                        out.setdefault(one(j), (e[k], None, None))
    return out


def macronize(en, reading):
    """put the long vowels of the reading into English spelt without them: every word of en
    that matches a stretch of romaji(reading) without its macrons takes its macrons"""
    if not reading:
        return en
    ro = romaji(reading)
    plain = unicodedata.normalize('NFKD', ro).encode('ascii', 'ignore').decode()
    words = re.split(r'([^A-Za-z]+)', en)
    for n, w in enumerate(words):
        if len(w) < 2 or not w.isalpha():
            continue
        i = plain.lower().find(w.lower())
        if i >= 0 and (w[0].isupper() or i > 0):
            m = ro[i:i + len(w)]
            words[n] = ''.join(c.upper() if o.isupper() else c for c, o in zip(m, w))
    return ''.join(words)


# Reppuuden's tables by Japanese (made once with its own names.table() on its disc):
# {table: {japanese: {"en", "full"}}}; its short forms were sized in its game (court titles
# <= 79 px, treasures <= 108 px), so they come first for those tables
REPPUUDEN = os.path.join(setup.ROOT, 'notes', 'reppuuden_tables.json')
REPPUUDEN_TABLE = {'castles': ['castles', 'sites'], 'provinces': ['provinces'], 'treasures': ['treasures'],
                   'courttitles': ['courttitles', 'offices']}


def init_tables(disc, recs=None):
    """tl/names/<table>.json proposals for the rows they lack; prints the rows without a source"""
    rep_all = json.load(open(REPPUUDEN, encoding='utf-8')) if os.path.exists(REPPUUDEN) else {}
    for name in TABLES:
        src = table_sources(name)
        rep = {}
        for t in REPPUUDEN_TABLE[name]:
            for j, e in rep_all.get(t, {}).items():
                rep.setdefault(j, e)
        rows = {r['id']: r for r in load(name)}
        new, none = 0, []
        for i, (top, diff) in enumerate(table(disc, name, recs)):
            r = rows.setdefault(i, {'id': i})
            for k, j in [(None, top)] + sorted(diff.items()):
                key = 'en' if k is None else 's%d' % k
                if key in r:
                    continue
                rd = src[j][2] if j in src else None
                if j in rep and (name in ('courttitles', 'treasures') or j not in src):
                    en, full = rep[j]['en'], rep[j].get('full')
                elif j in src:
                    en, full = (src[j][1], src[j][0]) if src[j][1] else (src[j][0], None)
                else:
                    none.append('%s %d %s %s' % (name, i, key, j))
                    continue
                r[key] = macronize(en, rd)
                if full and k is None:
                    r['full'] = macronize(full, rd)
                new += 1
        rows = {k: v for k, v in rows.items() if len(v) > 1}
        dump_rows(os.path.join(TL_NAMES, name + '.json'), [rows[k] for k in sorted(rows)])
        print('%s: %d proposals, %d without a source' % (name, new, len(none)))
        for x in none:
            print('  ' + x)


def init(disc, recs=None):
    """add proposals to tl/names/officers.json for the person ids it lacks; notes to NOTES"""
    jpn = officers(disc, recs)
    reads = readings(disc, recs)
    pr = Proposer()
    others = family_readings(pr, jpn, reads)
    have = {r['id']: r for r in load('officers')}
    notes = []
    for pid, (top, diff) in jpn.items():
        if pid in have:
            continue
        en, note = pr.propose(top, reads.get(top[0] + top[1], ''), others)
        row = {'id': pid, 'en': en}
        if note:
            notes.append('%d %s%s %s: %s %s -- %s' % (pid, *top, reads.get(top[0] + top[1], ''), *en, note))
        for k, v in sorted(diff.items()):
            e, n = pr.propose(v, reads.get(v[0] + v[1], ''), others)
            row['s%d' % k] = e
            if n:
                notes.append('%d s%d %s%s %s: %s %s -- %s' % (pid, k, *v, reads.get(v[0] + v[1], ''), *e, n))
        have[pid] = row
    dump_rows(os.path.join(TL_NAMES, 'officers.json'), [have[k] for k in sorted(have)])
    with open(NOTES, 'w', encoding='utf-8') as f:
        f.write('\n'.join(notes) + '\n')
    return len(have), len(notes)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'check'
    disc = iso.Disc(setup.CLEAN)
    recs = disc.records()
    if cmd == 'export':
        path, rows = export(disc, recs)
        print('%d officers -> %s' % (len(rows), path))
    elif cmd == 'init':
        print('tl/names/officers.json: %d rows, %d notes -> %s' % (*init(disc, recs), NOTES))
    elif cmd == 'init-tables':
        init_tables(disc, recs)
    elif cmd == 'check':
        try:
            p = pairs(disc, recs, quiet=False)
        except ValueError as e:
            sys.exit(str(e))
        print('%d pairs OK' % len(p))
    elif cmd in ('pairs', 'find'):
        words = sys.argv[2:]
        for j, e in sorted(pairs(disc, recs).items()):
            if not words or any(w in j or w.lower() in e.lower() for w in words):
                print('%s\t%s' % (j, e))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
