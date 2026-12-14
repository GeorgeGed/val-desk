# Roster lane 2 (branch lane/roster2): the 2027 Kickoff teams and the off-season roster check

George, 14 Dec 2026: "use every single twitter source", "we need twitter accounts like rocketbullets etc", "only
famous lineups, add sheep esports, sheep valorant, rocketbullets, etc". The xall lane left two gaps: 17 teams in
or near the 2027 Kickoffs were not on the roster (cards about them held for a missing flag, and their own X
accounts were never read), and many people rows were a season old (TenZ still a streamer, HYUNMIN at DRX, kiNgg
at LEV, crashies at FNC). This lane adds those teams, checks every team's 2027 roster against Liquipedia, and
keeps the one rule that means "a partner team" from growing with the roster. The famous-lineups rule is untouched.

## What changed

**Teams: 50 -> 67** (engine/data/roster_teams.json). The 17 new rows are appended at the end, so the old rows keep
their place (the roster index keeps the first row a name hits). No existing code was renamed; the old rows only
gained a `tier`:

| tier | meaning | teams |
|---|---|---|
| partner | a VCT league team in 2026 or a partner in 2027 (Liquipedia VCT/2026/<region> League/Kickoff, VCT/2027/Partnered_Teams); the only tier `results.covered` counts | the 46 league teams already on the roster, plus CR, GAM, WBG, NOVA |
| kickoff | in a 2027 Kickoff without being a partner | SRB, XIP (already on the roster), MDR, FCB, MMM, GS, 2G, QTD |
| contender | still playing for an open Kickoff slot on 14 Dec | 9Z, YFP, ELV (Americas: LATAM final 16 Dec, LCQ 17-18 Dec), SHP, RNTX (Pacific LCQ 17-20 Dec), AQ, URS (China Omega, until 20 Dec) |
| challenger | none of these | EF, KBG |

New teams (flag = the org's country, Liquipedia's `|location=`, the rule the existing rows follow; Mix My Miks has
no Liquipedia page and takes 🇪🇺 from its own X profile):

| Code | Team | Flag | Region | Tier | Own X account |
|---|---|---|---|---|---|
| MDR | Mandatory | 🇫🇷 | emea | kickoff | @MandatoryGG |
| FCB | Barça eSports | 🇪🇸 | emea | kickoff | @FCBeSports |
| MMM | Mix My Miks | 🇪🇺 | emea | kickoff | @MIXMYMIKS |
| GS | Galatasaray Esports | 🇹🇷 | emea | kickoff | @GSEsports |
| 2G | 2GAME Esports | 🇧🇷 | americas | kickoff | @2GAMEgg |
| QTD | QT DIG∞ | 🇯🇵 | pacific | kickoff | @QT_DIG |
| CR | Crazy Raccoon | 🇯🇵 | pacific | partner | @crazyraccoon406 |
| GAM | GAM Esports | 🇻🇳 | pacific | partner | @GAMValorant |
| WBG | Weibo Gaming | 🇨🇳 | china | partner | @WBGEsports |
| NOVA | Nova Esports | 🇭🇰 | china | partner | @NovaEsportsTeam |
| 9Z | 9z Team | 🇦🇷 | americas | contender | @9zTeam |
| YFP | YFP | 🇺🇸 | americas | contender | @YFP_gg |
| ELV | Elevate | 🇺🇸 | americas | contender | @ElevateGG, @ElevateGG_BR |
| SHP | Sharper Esports | 🇹🇭 | pacific | contender | @SharperEsport |
| RNTX | Revenant XSpark | 🇮🇳 | pacific | contender | @RevenantGGWP |
| AQ | Any Questions Gaming | 🇨🇳 | china | contender | @AQVALORANT |
| URS | Unsettled Resentment | 🇨🇳 | china | contender | none found |

Aliases are only ones that cannot hit ordinary words, because the photos lane finds team names in any case: no
"Weibo", "Any Questions" or "Your Favorite Player" alias, and Unsettled Resentment is URS with the alias "UR" (two
letters are never matched in free text). Logos are Liquipedia Commons files for all but Mix My Miks (none, like
M8 and SRB today).

**People: 539 -> 672 rows** (engine/data/roster_people.json). 279 existing rows changed, 133 added at the end (85 on
the new teams, 48 missing players and head coaches of existing teams). Handles never change. Every team page was
read (66 pages: the 50 existing teams and 16 new ones; Mix My Miks has none), plus the Kickoff pages. What a
row says now:

- moved to a roster team: team_code, squad_status "active", and the role when it changed;
- left for a team that is not on the roster, or for none: team_code emptied (the photos lane picks a team's
  people by team_code alone, so a leaver left on the old team would front its cards);
- benched: squad_status "inactive"; back from the bench: "active";
- new people: every 2027 player, sub and head coach of each new team, and the missing players and head coaches
  of existing teams. Flag = Liquipedia's nationality (the team page's squad table, checked against the player's
  own page wherever there is one, 240 pages: no disagreement), flag_verified true. No birthdate, so no birthday
  cards for them yet.
- new field `joined` (Liquipedia's join date, YYYY-MM-DD) on 226 of the moved and added rows (all that have a
  Liquipedia join date; Mix My Miks has none); the results lane reads it (see Code).

T1 and G2 match what the coordinator relayed from the teams' own posts, and Liquipedia agrees: T1 = crashies,
BuZz, TenZ, iZu, stax; head coach Sacy; Sungmin is T1's coach (both of his duplicate rows moved from NS). G2 =
HYUNMIN, Sato, trent, kiNgg, leaf; head coach JoshRT, assistant coach shhhack, performance coach Robert Yip (the
existing row "Robert": real name and the alias "Yip" filled in). Meteor is at QT DIG∞, not T1. Nothing from
@NYCMayor was used.

Moves and changes (each from the teams' Liquipedia pages; T1 and G2 also from their own posts):

- Joined a roster team (new code; old code and new role in brackets):
  - TE: 3water (from TEC, assistant coach), AfteR (from TEC, head coach), CHICHOO (from EDG), Nicc (from DRG), nobody (from EDG)
  - DRG: AAAAY (from FPX), lucas (from TEC)
  - FNC: ANGE1 (from NAVI, head coach), Minny (from M8), marteen (from M8), valyn (from G2)
  - CR: Akame (from DFM), Meiy (from DFM), NorthernLights (from DFM, assistant coach), SugarZ3ro (from ZETA), Vorz (from DFM, head coach), akame (from DFM)
  - M8: Alfajer (from FNC), Boaster (from FNC), Desmo (from FNC, assistant coach), Ruxic (from NAVI), kaplan (from M80)
  - TEC: Anaks (from BLG, coach)
  - VARREL: Ash (from GEN), Jovi (from RRQ, coach), RaxcaL (from GEN), Raxcal (from GEN)
  - SRB: Boni (from M80), Kyu (from M80), NiSMO (from M80)
  - MDR: CyvOph (from NAVI, sub), MiniBoo (from TL), Veqaj (from FNC), starxo (from M8)
  - GEN: Dambi (from NS), MaKo (from DRX)
  - 9Z: Dantedeu5 (from KRU)
  - URS: Deryeon (from WOL), Yiyee (from TE, coach)
  - WBG: Erv (from TYL), Lysoar (from XLG)
  - RRQ: Faded (from EG, head coach), pho (from EG, assistant coach), xavi8k (from GE)
  - G2: HYUNMIN (from DRX), Sato (from LEV), kiNgg (from LEV)
  - JDG: JeXeN (from BLG, assistant coach), glacier (from WOL)
  - YFP: Jerrwin (from SEN)
  - AG: Jinggg (from PRX), Spring (from WOL)
  - EF: KROSTALY (from FUT), s0pp (from FUT), sociablEE (from FUT)
  - FS: Kr1stal (from GE), ara (from GX)
  - FUT: Mavera (from M8, head coach), Wo0t (from TH), aspas (from MIBR)
  - QTD: Meteor (from T1)
  - SEN: OXY (from C9), Zellsis (from C9, sub), aceu (team_code was "Sentinels"), brawk (from NRG), keiko (from NRG)
  - NV: Paincakes (from EG), exa (from SRB), v1c (from C9)
  - PRX: PatMen (from GE), Primmie (from FS), primmie (from FS)
  - FCB: Proxh (from M8), purp0 (from TL)
  - T1: Sacy (head coach), Sungmin (from NS), TenZ (player), crashies (from FNC), sungmin (from NS, coach)
  - AQ: Scales (from TYL), koalanoob (from FUR)
  - BLG: Smoggy (from EDG), alvinboy (from M80)
  - VIT: Szed (from FNC), jawgemo (from G2)
  - NS: UdoTan (from GE)
  - GS: Viento (from BBL, head coach), nekky (from EF)
  - 2G: Zanatsu (from FX)
  - XLG: ZmjjKK (from EDG), d4v41 (from PRX)
  - LOUD: artzin (from FUR), basic (from FUR), cortezia (from SEN)
  - GAM: crazyguy (from RRQ)
  - NRG: eeiu (from FUR), zekken (from MIBR)
  - LEV: erde (from LOUD), lukxo (from LOUD)
  - ZETA: yatsuka (from DFM)
- Left their team for one off the roster, or for none (team_code emptied):
  - GE: Aimix, Fields, Juv3nile, Platoon, Taeri, UnknowN, taeri, vladk0r
  - PRX: Anderzz, Wendler
  - DRX: Argency, BeYN, free1ng, termi
  - G2: BABYBAY, babybay
  - TL: Bacon9, Kicks, cauzed, trexx, wayne
  - AG: Bai
  - TYL: Billyo
  - GEN: Blank, Efina, peri
  - TH: Boo, koshmaras
  - FUR: C0M, Kamino, Shyy, lukzera, shaW
  - VARREL: C1ndeR, Klaus, R3THME, Zexy, oonzmlp, zexy
  - KBG: COLDFISH, Mccarthy_404, Snail, Ying, suyjing
  - DFM: Caedye, Melofovia
  - T1: CheongGak, DH, KDG, Munchkin
  - M8: Click, H1ber, KUNDIKUNDI, bipo
  - LOUD: Darker, Wenty, balax, cauanzin
  - VIT: Derke, PAL
  - FNC: ENGH
  - NAVI: ExiT, Filu, Flynn, Salah, chloric, hiro, salah
  - C9: FireBallOps, Immi, Jackk, Veer
  - GX: Flickless, Jesse, Jupi, Mew, neT, pipsoN, tomaszy, wayLander, westside
  - FS: FrosT, Sushiboys, sushiboys, thyy
  - NV: GLYPH, nightz
  - TEC: Haodong
  - EF: Izzy, audaz
  - SEN: JonahP, Marved, Reduxx, reduxx
  - PCF: Koyo, NINJA, ZaeS, al0rante, qpert, seven, thinkii, waddle
  - RRQ: Kushy, Rebecca, Tomy, Warbirds, Xan, xan
  - FPX: LEGIJA, YorkMonster
  - ZETA: Mini, Xdll
  - SRB: NaturE, satellite
  - XLG: Rarga, hvoya
  - TS: Rbtx, STYRON, Zeus, kellyS, naTz, natz, yamyam yui
  - KRU: Saadhak, heat, mwzera, saadhak
  - FUT: Vlad, xeus
  - 100T: Zikz
  - WOL: alexRr, aluba, yosemite
  - EG: bao, dgzin, meco1e, potter, supamen, zerona
  - MIBR: fRoD, tex
  - EDG: heav1n
  - DRG: vo0kashu
  - NS: yoman
- Squad status: CigaretteS -> active; Crewen -> inactive; Demon1 -> inactive; Harmii -> active; Mazino -> inactive; NoMan -> inactive; P0PPIN -> inactive; Rossy -> inactive; Spear -> inactive; Spin -> inactive; Sylvan -> inactive; Tommy -> active; Verno -> inactive; WKN -> inactive; Xccurate -> active; Xiesta -> inactive; ZE1SH -> active; ZynX -> inactive; ardiis -> active (streamer); keznit -> inactive; lovers rock -> inactive; s0m -> active; skyeSG -> inactive; sword9 -> active (assistant coach)
- Other fixes: ANXiOS: role 'player' -> 'analyst'; CoJo: flag '🇺🇸' -> '🇬🇧'; Crws: role 'player' -> 'head coach'; JoshRT: role 'staff' -> 'head coach'; Lizhi: role 'player' -> 'streamer'; Robert: real_name None -> 'Robert Yip', aliases [] -> ['Yip', 'Robert Yip']; Viva: role 'player' -> 'assistant coach'; pa1ka: role 'player' -> 'streamer'; shhhack: role 'staff' -> 'assistant coach'; vora: flag '🇺🇸' -> '🇨🇦'; yasiek: role 'player' -> 'streamer'
- 14 rows also got their Liquipedia page or X handle filled in from the player's own Liquipedia page.

People added (flag, and the role when not a player):

- AG: Fayde 🇲🇾 (head coach)
- BBL: oroni 🇹🇷, ComeBack 🇹🇷
- BLG: itopata 🇧🇬 (head coach)
- DFM: gyen 🇯🇵, Lakia 🇰🇷, Minty 🇯🇵, popogachi 🇯🇵, Suggest 🇰🇷, ENZA 🇯🇵 (head coach)
- DRG: Verse 🇨🇳
- DRX: apeX 🇰🇷, NGen 🇰🇷, XoNs 🇰🇷, winter 🇰🇷
- FPX: 77even 🇱🇹, Ye 🇨🇳, Ann 🇨🇳 (head coach)
- FUT: batujnax 🇹🇷, hezacoil 🇹🇷
- GEN: Ray 🇰🇷
- GX: globeX 🇷🇺, sickrey 🇷🇺, Vitie 🇷🇺, ZachKappa 🇬🇧, Aska 🇪🇸 (head coach)
- M8: kozzy 🇷🇴, Magnum 🇨🇿
- NV: Xeppaa 🇺🇸
- PCF: Gloomy 🇹🇷, sh0ut 🇹🇷, sh1ngo 🇹🇷, VdekJeNN 🇹🇷, BadreX 🇹🇷, pedro7 🇹🇷 (head coach)
- SEN: canezerra 🇺🇸
- TE: Toosy 🇨🇳
- TYL: xihe 🇨🇳
- VARREL: Jinboong 🇰🇷
- XIP: aLerT 🇹🇭, Canady 🇹🇭, doffy 🇹🇭, endoist 🇹🇭, Surf 🇹🇭, ASI 🇹🇭 (head coach)
- XLG: Sharks 🇨🇳
- ZETA: KEN 🇰🇷, Astell 🇰🇷 (head coach)
- MDR: runneR 🇲🇰, HyP 🇫🇷 (sub), Larsson 🇫🇷 (head coach)
- FCB: Fit1nho 🇪🇸, MONSTEERR 🇨🇿, Pa1ze 🇩🇰, meisoN 🇪🇸 (head coach)
- GS: Padisah 🇹🇷, windett 🇹🇷, WerlasS 🇹🇷, Zeask 🇹🇷, Slaughter 🇹🇷
- 2G: frz 🇧🇷, gobera 🇧🇷, xenom 🇧🇷, prozin 🇧🇷, gaabxx 🇧🇷 (head coach)
- QTD: misaya 🇯🇵, Kippei 🇯🇵, Yuran 🇯🇵, TenTen 🇰🇷, Relife 🇯🇵 (head coach)
- CR: Aace 🇯🇵, CLZ 🇯🇵
- WBG: Satoshi 🇨🇳, Yoyo 🇹🇼, heybay 🇭🇰, Leav3u 🇨🇳, Razziss 🇷🇺 (sub), Milan 🇳🇱 (head coach)
- NOVA: GuanG 🇨🇳, Ezeir 🇨🇳, Green 🇹🇼, qiutiaN 🇹🇼, swagzor 🇷🇺, kodeth 🇩🇪, cb 🇨🇳, 24K 🇨🇳 (head coach)
- 9Z: Melser 🇨🇱, rubkkoide 🇦🇷, Siduzord 🇧🇷, Tacolilla 🇨🇱, phonics 🇧🇷 (head coach)
- YFP: flyuh 🇺🇸, moose 🇨🇦, Notexxd 🇧🇲, toozy 🇺🇸, Ivansk1r 🇵🇱 (head coach)
- ELV: dth 🇧🇷, maestr0 🇧🇷, kon4n 🇧🇷, zap 🇧🇷, Brinks 🇧🇷, eternal 🇧🇷 (head coach)
- SHP: Kadoom 🇹🇭, Apinya 🇹🇭, Laz 🇹🇭, PTC 🇹🇭, NIZ 🇹🇭, Niffy 🇹🇭 (sub), Leaf 🇹🇭 (head coach)
- RNTX: Hoax 🇮🇳, venka 🇮🇳, DcRulz 🇮🇳, hellff 🇮🇳, Lightningfast 🇮🇳, GodspeedxD 🇮🇳 (coach)
- AQ: S1Mon 🇹🇼, juicy 🇸🇬, 5CM 🇨🇳, Yanggg 🇨🇳, Sunshine 🇨🇳 (head coach)
- URS: Ninebody 🇨🇳, qiuye 🇨🇳, CXIX666 🇲🇳, MarT1n 🇨🇳, Knyzl 🇨🇳, F1shzz 🇨🇳 (sub), Biank 🇨🇳 (head coach)
- MMM: ip0TT 🇹🇷, Tr0mA 🇲🇦, nysHAA 🇫🇷, Yuta 🇫🇷, Neptunee 🇫🇷, fistie 🇷🇺 (head coach)

Duplicate rows the roster already had (Akame/akame, RaxcaL/Raxcal, Sungmin/sungmin, BABYBAY/babybay and 17 more
pairs) were changed together and not merged.

**X accounts** (engine/data/sources.json 532 -> 549 rows; team_accounts.json 183 -> 202):

- 17 team accounts added (tier official, normal priority, speaker_team = the team code, enabled): @MandatoryGG (filter valorant), @FCBeSports (filter valorant), @MIXMYMIKS, @GSEsports (filter valorant), @2GAMEgg, @QT_DIG (filter valorant), @crazyraccoon406 (filter valorant), @GAMValorant, @WBGEsports (filter valorant), @NovaEsportsTeam (filter valorant), @9zTeam (filter valorant), @YFP_gg (filter valorant), @ElevateGG (filter valorant), @ElevateGG_BR (filter valorant), @SharperEsport (filter valorant), @RevenantGGWP (filter valorant), @AQVALORANT. The filter is on for orgs that post other games too, as for @FNATIC; VALORANT-only accounts read every post.
- @XiptoEsports had speaker_team null, so the desk read it as a league account; now XIP.
- 77 player and staff accounts follow their person to the new team: 1artzin LOUD, 777eeiu NRG, _s0pp EF, Akame_o3 CR, Alfajervl M8, Anaks000 TEC, ara999_ FS, Ashvlrt VARREL, aspaszin FUT, basicvlr LOUD, brawk SEN, corteziafps LOUD, Crashies T1, crazyguyfps GAM, CyvOph MDR, d4v41vlr XLG, Dambi_vlrt GEN, Dantedeu5 9Z, DeryeonVAL URS, DesmoFPS M8, EDGCHICHOO TE, erdeatovich LEV, exavl NV, Faded_VL RRQ, goktugalpcebi GS, GyeongggW NS, HyunminVAL G2, ImJoviGG VARREL, imthemarteen FNC, iuc43 DRG, jawgemo VIT, JerrwinVal YFP, Jingggxd AG, keikofps SEN, kiNggfps G2, koalanoob AQ, Kr1stalru FS, krostaly EF, Lft_Oxy SEN, Lights_vl CR, loud_lukxo LEV, lysoar21586 WBG, M1niBoo MDR, MakoVlrt GEN, MaveraFPS FUT, meiyfps CR, Meteorvlrt QTD, minnyfn FNC, nekkyvl GS, nobodyVal TE, OfficialANGE1 FNC, OfficialBoaster M8, PaincakesVAL NV, patmenVLR PRX, phoFPS RRQ, proxhh FCB, purp03 FCB, Raxcal_vlrt VARREL, ruxicvlr M8, sato_pequeno G2, SmoggyO_o BLG, SnowFake769437 PRX, sociablEEvl EF, SpringVLRT AG, starxo5 MDR, SugarZ3roVL CR, Sungmin_So T1, v1c_cs NV, v6rzu CR, valynfps FNC, VeqajVLR MDR, WootVL FUT, xavi8k_ RRQ, yatsuka_07 ZETA, zekkenVAL NRG, zellsis SEN, zmjjkk XLG.
- 80 accounts of people who left for a team off the roster, or for none, have speaker_team emptied (their posts read as the person, with no team).
- team_accounts.json: the 17 new team accounts, plus @Sentinels (SEN) and @XiptoEsports (XIP), which were sources without a row; 54 staff accounts follow their person.

**Code** (tests: engine/tests/core/test_roster_kickoff.py, 28 tests):

- `news/roster.py`: `TEAM_TIERS` and `is_partner(team)`. A row without a tier counts as a partner (the n8n seed
  the news tests read has none, and the rules that ask were written when the roster held only league teams).
- `desk/results.py` `covered()`: with tierFilter off, a tier-2 match is covered only when both teams are partners
  (or in Settings -> famousTeams). Before, any two roster teams counted; with the Kickoff qualifiers and contenders
  on the roster that would have opened their open-qualifier and Challengers matches. Tier-one events, the
  Kickoffs included, are covered whoever plays, as before.
- `desk/results.py` `face_of()`: the player who fronts a result card is the best-rated one from before the
  off-season, because a signing has no Riot photo in the new kit yet. That used to work only because the roster
  still had signings at their old team; once the roster was right, keiko would have fronted Sentinels' card in
  an NRG photo (the results tests caught it). Now a player who joined less than 75 days ago (`joined`) comes after
  the rest of his team. With no date or no clock it behaves as before.
- `news/lptransfers.py`: docstring only. Liquipedia transfer rows keep every roster tier on purpose: a Kickoff
  team signing someone is VCT news.
- Existing tests whose expected text came from the old roster: test_board_get (67 teams), test_clips (QT DIG∞
  now has a flag and is a subject), test_sources_tick and e2e test_sources_e2e (cortezia is LOUD's, AAAAY is
  Dragon Ranger Gaming's), test_x_filter (58 accounts with the valorant filter: 45 + 13).

Not changed: triage's FAMOUS_TEAM_CODES and FAMOUS_PEOPLE (a test pins both; no new team is famous), the seed
files, Settings, the live desk.

Full suite: 783 passed, 4 skipped (the worktree baseline was 755 passed, 4 skipped).

## How it was checked

- Kickoff participants: Liquipedia VCT/2027/{Americas,EMEA,Pacific,China}/Kickoff (team cards and lineups), the
  qualifier subpages, VCT/2027/Partnered_Teams, Riot's "The Full 2027 VCT Season Format"
  (https://valorantesports.com/en-us/news/the-full-2027-vct-season-format), and @RocketBullets' list of the 12 EMEA
  teams (https://x.com/RocketBullets/status/2129727966045417868).
- Tiers: Liquipedia VCT/2026/<region> League/Kickoff for the 2026 league teams, VCT/2027/Partnered_Teams for 2027.
- Rosters: each team's Liquipedia page (squad tables: active, inactive, former, organisation), parsed at least 35 s
  apart; player infoboxes 50 per request for country and X handle. About 175 Liquipedia requests in all,
  descriptive User-Agent, no API key, no 429 or 403.
- X: twitterapi.io (key piped from Secret Manager, never printed or stored): 42 calls for the account checks and
  the T1, G2, Mix My Miks and GAM posts, well under $0.20. No Claude API spend.

Sources per new team:

- MDR Mandatory: https://liquipedia.net/valorant/Mandatory ; https://liquipedia.net/valorant/VCT/2027/EMEA/Kickoff ; https://x.com/RocketBullets/status/2129727966045417868
- FCB Barça eSports: https://liquipedia.net/valorant/Barça_eSports ; https://liquipedia.net/valorant/VCT/2027/EMEA/Kickoff ; https://x.com/RocketBullets/status/2129727966045417868
- MMM Mix My Miks: https://x.com/RocketBullets/status/2129727881756713430 ; https://x.com/SergeyFist/status/2132088049253204196 ; https://liquipedia.net/valorant/VCT/2027/EMEA/Kickoff
- GS Galatasaray Esports: https://liquipedia.net/valorant/Galatasaray_Esports ; https://liquipedia.net/valorant/VCT/2027/EMEA/Kickoff ; https://x.com/RocketBullets/status/2129727966045417868
- 2G 2GAME Esports: https://liquipedia.net/valorant/2GAME_Esports ; https://liquipedia.net/valorant/VCT/2027/Americas/Kickoff
- QTD QT DIG∞: https://liquipedia.net/valorant/QT_DIG ; https://liquipedia.net/valorant/VCT/2027/Pacific/Kickoff
- CR Crazy Raccoon: https://liquipedia.net/valorant/Crazy_Raccoon ; https://liquipedia.net/valorant/VCT/2027/Pacific/Kickoff ; https://liquipedia.net/valorant/VCT/2027/Partnered_Teams
- GAM GAM Esports: https://liquipedia.net/valorant/GAM_Esports ; https://liquipedia.net/valorant/VCT/2027/Pacific/Kickoff ; https://liquipedia.net/valorant/VCT/2027/Partnered_Teams
- WBG Weibo Gaming: https://liquipedia.net/valorant/Weibo_Gaming ; https://liquipedia.net/valorant/VCT/2027/China/Kickoff ; https://liquipedia.net/valorant/VCT/2027/Partnered_Teams
- NOVA Nova Esports: https://liquipedia.net/valorant/Nova_Esports ; https://liquipedia.net/valorant/VCT/2027/China/Kickoff ; https://liquipedia.net/valorant/VCT/2026/China_League/Kickoff
- 9Z 9z Team: https://liquipedia.net/valorant/9z_Team ; https://liquipedia.net/valorant/VCT/2027/Americas/Kickoff/Latin_America
- YFP YFP: https://liquipedia.net/valorant/YFP ; https://liquipedia.net/valorant/VCT/2027/Americas/Kickoff/Last_Chance_Qualifier
- ELV Elevate: https://liquipedia.net/valorant/Elevate_(American_team) ; https://liquipedia.net/valorant/VCT/2027/Americas/Kickoff/Last_Chance_Qualifier
- SHP Sharper Esports: https://liquipedia.net/valorant/Sharper_Esports ; https://liquipedia.net/valorant/VCT/2027/Pacific/Kickoff/Last_Chance_Qualifier
- RNTX Revenant XSpark: https://liquipedia.net/valorant/Revenant_XSpark ; https://liquipedia.net/valorant/VCT/2027/Pacific/Kickoff/Last_Chance_Qualifier
- AQ Any Questions Gaming: https://liquipedia.net/valorant/Any_Questions_Gaming ; https://liquipedia.net/valorant/China_National_Tournament/2026/Omega
- URS Unsettled Resentment: https://liquipedia.net/valorant/Unsettled_Resentment ; https://liquipedia.net/valorant/China_National_Tournament/2026/Omega

Existing teams: each team's own page, https://liquipedia.net/valorant/<page>, for these pages: 100_Thieves, All_Gamers, BBL_Esports, Bilibili_Gaming, Cloud9, DetonatioN_FocusMe, Dragon_Ranger_Gaming, DRX, EDward_Gaming, Eternal_Fire, Evil_Geniuses, Fnatic, FunPlus_Phoenix, FULL_SENSE, FURIA, FUT_Esports, G2_Esports, Global_Esports, Gen.G_Esports, GIANTX, JD_Gaming, KeepBest_Gaming, Karmine_Corp, KRÜ_Esports, Leviatán, LOUD, Gentle_Mates, MIBR, Natus_Vincere, NRG, Nongshim_RedForce, ENVY, PCIFIC_Esports, Paper_Rex, Rex_Regum_Qeon, Sentinels, Shopify_Rebellion_Black, T1, Trace_Esports, Titan_Esports_Club, Team_Heretics, Team_Liquid, Team_Secret, TYLOO, VARREL, Team_Vitality, Wolves_Esports, Xipto_Esports, XLG_Esports, ZETA_DIVISION.
T1's and G2's 2027 rosters also from their posts: https://x.com/T1/status/2120713200475750401 (TenZ, 12 Nov),
https://x.com/T1/status/2121075582612189388 (Sacy, 13 Nov), https://x.com/G2VALORANT/status/2128912331912753462
(4 Dec).

## Second pass for news accounts ("etc")

Nothing new qualifies. Eight X searches for VALORANT news (roster sources, signings, announcements, leaks, Kickoff
and LCQ posts from 30 Nov on, with 50 to 200+ likes) were checked author by author. Every English account with 10k+
followers that posts its own VALORANT news is already a source (@Sheep_VALORANT, @Sheep_Esports, @RocketBullets,
@ValorantUpdated, @VALO2ASIA, @Tanmayy and the official league accounts). The rest: @PolymarketVAL
(our own; xall rejected it), @thegameawards (not VALORANT), @Spideraxe30 (mostly League), @Tombizz (a caster's
opinions), a Japanese streamer, and accounts under 10k.

## Left alone or unverified

- Flags left empty: none on the 133 new rows. Four existing rows have none and were not touched: SUYGETSU and Shao
  ("non-representing" on Liquipedia), Fluctra and Rob Moore.
- 45 rows whose team page does not list them were left as they are: mostly staff and streamers, the FX and M80
  rows (teams not on the roster), and old duplicates such as "LewN", "yaotziN." and "skye". Five more were not on
  their team's page but were fixed from other pages: alvinboy, Boni and NiSMO (on BLG's and SRB's pages), CoJo's
  flag and Robert's name.
- GAM Esports: only crazyguy is announced (Liquipedia, and @GAMValorant up to 12 Dec). No other player and no
  coach yet.
- KRÜ, MIBR and Team Heretics: their 2027 squads are TBD on the Kickoff pages; only what their own pages show was
  changed.
- nAts stays active at TL: TL's page has him inactive since 15 Oct, but the EMEA Kickoff page lists him in TL's
  lineup.
- Not added (no Liquipedia page and no team account found): Leones (LATAM final against 9z, 16 Dec), Kryon and
  MeatZn (Pacific LCQ, 17-20 Dec), Victory No Limits and A Team (China's Omega slots, until 20 Dec). Unsettled
  Resentment has no X account.
- Aurora is not in a Kickoff (EMEA's two open slots went to Mandatory and Barça), so it is not on the roster;
  Derke left VIT for Aurora and now has no team_code.
- Teams that left VALORANT stay on the roster with their tier, players moved off: Cloud9 (4 Dec), Evil Geniuses
  (2 Nov), FURIA (2 Nov), Global Esports (19 Oct), Wolves (9 Dec).

## Deploy notes

- Data plus small code changes in news/roster.py and desk/results.py. The data files are baked into the image,
  so they go live with the next build and deploy of val-desk. No Settings change, no migration, nothing to
  backfill.
- Results: tierFilter is on in the live Settings, so `covered()` behaves as today. Kickoff matches are tier one and
  were already covered; the new teams now get roster names and flags on those cards. Result photos skip signings
  for 75 days after they join.
- News: cards about the new teams stop holding for "not in roster_teams and the post gives no flag", and their
  people resolve with flags. 17 more official X accounts are polled (no fast lane).
- Same-day story keys for the new teams change from a bare name to the roster name (newslane `_club_id`), so a
  story drafted before the deploy and one after it on the same day may not merge. Once only.
- Not deployed, not merged, no live settings touched.

## Questions for George

1. Elevate: Liquipedia has the org as American, so the roster says 🇺🇸 like every team, but the VALORANT squad is
   Brazilian and the team also posts as @ElevateGG_BR. Switch it to 🇧🇷?
2. Mix My Miks has no org and no Liquipedia page: 🇪🇺, as @RocketBullets and its own profile write it. Fine?
3. Three existing team flags disagree with Liquipedia's location and were left alone: Eternal Fire 🇹🇷 (Liquipedia:
   Hungary), Team Secret 🇵🇭 (Indonesia), Xipto 🇹🇭 (Singapore). Keep them?
4. Four people flags now follow Liquipedia: vora 🇺🇸 -> 🇨🇦, CoJo 🇺🇸 -> 🇬🇧, alvinboy 🇨🇳 -> 🇨🇦 (now BLG), Boni
   🇵🇭 -> 🇺🇸 (now SRB). Say if any was set on purpose.
5. SRB, XIP, EF and KBG are on the roster but are not partners, so with tierFilter off their tier-2 matches are no
   longer covered (before, any roster team counted). OK?
6. Add Leones, Kryon, MeatZn, VNL or A Team if they qualify (16-20 Dec)?
