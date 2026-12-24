"""Colvia user-guide plates. Generate the bilingual SVG sources with Python 3."""
from pathlib import Path
import re
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT/'manual/assets/gallery'
W = 960
INK = '#1E2A28'
TEAL = '#1F5F5B'
SUB = '#475E59'
PAPER = '#FAFBF9'
LINE = '#C6D8D3'
MINT = '#E0F2EC'
SNOW = '#FFFFFF'
GOLD = '#805217'
WARM = '#FFF0D9'
ICONS = {
 'page':'M5 2h9l5 5v15H5z M14 2v6h5 M8 12h8 M8 16h6',
 'shield':'M12 2l9 4v5q0 7-9 11-9-4-9-11V6z M8 12l3 3 5-6',
 'person':'M5 21v-2q0-5 7-5t7 5v2 M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
 'chat':'M4 3h16q2 0 2 2v11q0 2-2 2H9l-6 4V5q0-2 1-2 M8 9h9 M8 13h5',
 'search':'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6',
 'copy':'M8 8h13v13H8z M4 16H3V3h13v1',
 'folder':'M2 5h8l2 3h10v12H2z M2 11h20',
 'tick':'M4 12l5 5L21 5',
 'lock':'M5 10h14v11H5z M8 10V7a4 4 0 1 1 8 0v3 M12 14v3',
}
def plate(kind,lang):
    def tr(ko,en):return ko if lang=='ko' else en
    items=[]
    add=items.append
    def box(x,y,w,h,fill=SNOW,stroke=LINE,r=16):
        add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}"/>')
    def text(x,y,label,size=20,fill=INK,bold=False,anchor='start'):
        add(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{700 if bold else 400}" text-anchor="{anchor}">{escape(label)}</text>')
    def path(d,c=TEAL,dash=False,arrow=False):
        style=(' stroke-dasharray="6 6"' if dash else '')+(f' marker-end="url(#{slug}-tip)"' if arrow else '')
        add(f'<path d="{d}" stroke="{c}" stroke-width="{2.6 if arrow else 2}" stroke-linecap="round" stroke-linejoin="round" fill="none"{style}/>')
    def icon(x,y,name,invert=False):
        add(f'<g transform="translate({x} {y})">')
        path(ICONS[name],SNOW if invert else TEAL)
        add('</g>')
    def arrow(x,y,x2,y2):path(f'M{x} {y}L{x2} {y2}',arrow=True)
    def tag(x,y,label,fg=TEAL):text(x,y,label,18,fg,True)
    def center(x,y,label,size=21,c=INK,b=True):text(x,y,label,size,c,b,'middle')
    slug=f'guide-{kind}-{lang}'
    if kind=='work':
        h=332
        title=tr('계획부터 수락까지','From plan to acceptance')
        desc=tr('에이전트가 계획을 제안하고 사용자가 범위와 최종 결과를 결정합니다.','The agent proposes a plan. You approve the scope and choose which revision to accept.')
        for i,(role,action,person) in enumerate([
            (tr('에이전트','Agent'),tr('계획 제안','Propose a plan'),False),
            (tr('사용자','You'),tr('범위 승인','Approve scope'),True),
            (tr('에이전트','Agent'),tr('작업·검사·제출','Edit, check, submit'),False),
            (tr('사용자','You'),tr('검토 후 수락','Review and accept'),True)]):
            x=26+i*236
            box(x,30,200,110,TEAL if person else SNOW,TEAL if person else LINE)
            icon(x+20,50,'person' if person else 'chat',person)
            text(x+54,70,role,18,SNOW if person else TEAL,True)
            center(x+100,111,action,19,SNOW if person else INK)
            if i<3:arrow(x+205,85,x+228,85)
        path('M834 147V176H598V149',dash=True,arrow=True)
        center(716,204,tr('수정 요청 후 다시 제출','Revise and resubmit'),17,TEAL)
        box(26,226,908,80,MINT,MINT)
        icon(50,254,'shield')
        text(90,258,tr('Colvia가 승인 범위와 제출본을 대조합니다.','Colvia checks the submission against the approved scope.'),21,TEAL,True)
        text(90,285,tr('검토한 판과 결정을 기록해 다음 대화에서 이어갈 수 있습니다.','Reopen the revision and decision in your next conversation.'),18,SUB)
    if kind=='copy':
        h=398
        title=tr('가명 사본의 이동 경로','How a pseudonym copy moves')
        desc=tr('승인한 사본으로 작업하고 선택한 결과만 기기에서 원래 이름으로 저장합니다.','The agent uses an approved copy. Restore names locally for a revision you choose.')
        box(26,26,438,346,MINT,MINT,20)
        icon(50,48,'lock')
        text(86,68,tr('내 기기 · Colvia','On this device · Colvia'),22,TEAL,True)
        box(50,91,390,91)
        tag(70,122,tr('사용자가 가명 지정','You choose the alias'))
        text(70,158,tr('푸른섬상점   →   기관 A','Blue Island Store   →   Organization A'),20)
        box(50,244,390,94)
        tag(70,276,tr('선택한 문서의 이름 복원','Restore names in the chosen revision'))
        text(70,312,tr('기관 A   →   푸른섬상점','Organization A   →   Blue Island Store'),20)
        center(244,221,tr('이름 대응표는 기기에 보관','Name mapping stays local'),18,TEAL)
        box(642,26,292,346,SNOW,LINE,20)
        icon(665,48,'shield')
        text(700,68,tr('별도 작업 에이전트','Isolated agent'),21,TEAL,True)
        box(664,91,248,91,TEAL,TEAL)
        center(788,126,tr('승인 사본','Approved copy'),21,SNOW)
        center(788,157,tr('기관 A · 재시도 3회','Organization A · 3 retries'),18,SNOW,False)
        arrow(788,190,788,232)
        box(664,244,248,94,WARM,WARM)
        center(788,279,tr('가명으로 쓴 검토판','Draft with aliases'),20,GOLD)
        center(788,311,'requirements.md',18,INK,False)
        center(553,202,'Windows · MXC',16,SUB,False)
        center(553,225,'Mac · Seatbelt + MCP',15,SUB,False)
        arrow(470,137,630,137)
        arrow(636,293,476,293)
        center(553,118,tr('승인 후 시작','Approve & start'),17,TEAL)
        center(553,273,tr('검토판 선택','Choose revision'),17,TEAL)
    if kind=='portal':
        h=390
        title=tr('결정의 근거를 찾아 채팅에서 이어가기','From evidence to a follow-up question')
        desc=tr('제안과 결정을 찾아 문장을 고른 뒤 출처와 함께 복사하고 직접 보냅니다.','Compare the proposal and decision, then copy selected passages with sources and send them yourself.')
        box(26,24,576,340,SNOW)
        box(48,46,532,54,MINT,MINT,12)
        icon(64,61,'search')
        text(104,81,tr('재시도','retries'),22,TEAL,True)
        for i,(doc,sub,note) in enumerate([
          ('Plan.md',tr('제안 · 최대 5회','Proposal · up to 5 retries'),tr('고객 대기 시간을 검토한 뒤 확정','Review customer wait times first')),
          ('Decision.md',tr('결정 · 최대 3회','Decision · up to 3 retries'),tr('고객의 대기 시간을 줄이기 위해 변경','Changed to reduce customer wait times'))]):
            y=138+i*119
            icon(60,y-21,'page')
            tag(98,y,doc)
            text(98,y+33,sub,22,INK,True)
            text(98,y+62,note,18,SUB)
            if not i:path('M54 221H574',LINE)
        arrow(610,197,650,197)
        box(662,24,272,340,TEAL,TEAL)
        for i,(name,act) in enumerate([('copy',tr('문장과 출처 복사','Copy with sources')),('chat',tr('채팅에 붙여넣기','Paste into chat')),('person',tr('확인 후 직접 전송','Review and send'))]):
            y=63+i*51
            icon(684,y-19,name,True)
            text(722,y,act,19,SNOW,True)
        path('M686 198H910','#74A09B')
        text(686,241,tr('“재시도 횟수를','“Why did we'),23,SNOW,True)
        text(686,277,tr('왜 줄였지?”','reduce retries?”'),23,SNOW,True)
        text(686,328,tr('선택한 내용만 공유','Share what you select'),17,'#D7EDE7')
    if kind=='architecture':
        h=483
        title=tr('Colvia 전체 구성','How Colvia fits together')
        desc=tr('평소 채팅에서 일을 맡기고 프로젝트 파일과 기기에 남은 기록을 각각 확인합니다.','Assign work in chat, then inspect project files and local records separately.')
        for x,label,caption,name in [(28,tr('평소 쓰는 채팅','Your chat'),'Codex · Claude Code','chat'),(354,'Colvia',tr('범위 확인 · 검토 기록','Scope checks · reviews'),'shield'),(680,tr('프로젝트 폴더','Project folder'),tr('작업 파일 · Git','Files · Git'),'folder')]:
            mid=x==354
            box(x,96,252,127,TEAL if mid else SNOW,TEAL if mid else LINE)
            icon(x+114,113,name,mid)
            center(x+126,169,label,23,SNOW if mid else INK)
            center(x+126,199,caption,18,SNOW if mid else SUB,False)
        center(480,38,tr('일반 Work · 에이전트가 직접 편집','Ordinary Work · The agent edits files directly'),20,TEAL)
        path('M154 88V62H806V87',arrow=True)
        arrow(287,159,343,159)
        path('M555 230V295H806V231',arrow=True)
        center(680,252,tr('Git 보호 Work','Protected Git Work'),18,TEAL)
        center(680,278,tr('수락한 변경만 반영','Apply accepted changes only'),16,SUB,False)
        path('M400 230V295H178V330',arrow=True)
        center(290,269,tr('검토 기록 저장','Save review history'),17,TEAL)
        box(28,342,904,111,MINT,MINT)
        for x,lab,what in [(178,tr('기기의 작업 기록','Local Work history'),tr('제출본 · 수락한 판','Submissions · decisions')),(480,tr('지식 포털','Knowledge portal'),tr('브라우저에서 검색','Search in your browser')),(782,tr('선택한 문서','Included documents'),tr('프로젝트 안팎의 자료','Project and external files'))]:
            center(x,387,lab,21,TEAL)
            center(x,421,what,18,SUB,False)
        arrow(308,394,347,394)
        arrow(652,394,613,394)
    source=f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {h}" width="{W}" height="{h}" role="img" aria-labelledby="{slug}-title {slug}-desc">
<title id="{slug}-title">{escape(title)}</title><desc id="{slug}-desc">{escape(desc)}</desc>
<defs><marker id="{slug}-tip" markerUnits="userSpaceOnUse" viewBox="0 0 8 8" markerWidth="9" markerHeight="9" refX="7" refY="4" orient="auto"><path d="M0 0L8 4L0 8Z" fill="{TEAL}"/></marker></defs>
<rect width="{W}" height="{h}" fill="{PAPER}"/>
<g font-family="Pretendard, -apple-system, 'Segoe UI', sans-serif">
"""+'\n'.join(items)+'</g></svg>\n'

    return source

def dark(svg):
    colors={PAPER:'#101D20',SNOW:'#1C3033',MINT:'#183F40',INK:'#F7FBF9',SUB:'#CEE2DF',LINE:'#435F60',TEAL:'#88D8C6',WARM:'#40321B',GOLD:'#FFDB9D','#D7EDE7':'#183B38','#74A09B':'#376261'}
    return re.sub('#[A-Fa-f0-9]{6}',lambda m: colors.get(m[0],m[0]),svg)

def build():
    DEST.mkdir(parents=True,exist_ok=True)
    for kind in ('work','copy','portal','architecture'):
        for lang in ('ko','en'):
            (DEST/f'guide-{kind}-{lang}.svg').write_text(plate(kind,lang),encoding='utf-8')

            (DEST/f'guide-{kind}-{lang}-dark.svg').write_text(dark(plate(kind,lang)),encoding='utf-8')

if __name__=='__main__':build()
