"""Headless checks for Mac review rows and reading-position transitions."""

import shutil
import subprocess
import unittest

from colvia.platforms.darwin_copy_review import MAC


def functions(first, following):
    start = MAC.index(f'function {first}(')
    return MAC[start:MAC.index(f'function {following}(', start)]


@unittest.skipUnless(shutil.which('node'), 'requires a local JavaScript interpreter')
class DarwinReviewRegressionTests(unittest.TestCase):
    def check_javascript(self, code):
        result = subprocess.run(
            ['node', '-'], input="const assert=require('node:assert/strict');\n" + code,
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_batch_whitespace_selects_wrapped_rows_without_selecting_margins(self):
        self.check_javascript(functions('insideSelection', 'activatePlace') + r'''
const frame={mode:'batch',actions:[['skip']],text:'첫째 🌷 위치가 긴 줄\n\n둘째 위치'};
const firstEnd=frame.text.indexOf('\n'), next=firstEnd+2;
const glyphs=[0,6,firstEnd+1,next];
const container={containerSize:{width:150}};
const body={textContainer:container,textContainerOrigin:{x:20,y:18},selectedRange:null,
    characterIndexForInsertionAtPoint(){return 2;},
    layoutManager:{numberOfGlyphs:glyphs.length,
        ensureLayoutForTextContainer(c){assert.equal(c,container);},
        glyphIndexForPointInTextContainer({x,y},c){
            assert.equal(x,0); assert.equal(c,container);
            return Math.min(Math.floor(y/17),glyphs.length-1);
        },
        lineFragmentRectForGlyphAtIndexEffectiveRange(glyph){
            return {origin:{x:0,y:glyph*17},size:{width:150,height:16}};
        },
        characterIndexForGlyphAtIndex(glyph){return glyphs[glyph];},
        glyphRangeForCharacterRangeActualCharacterRange(r){return r;},
        boundingRectForGlyphRangeInTextContainer(r){
            return {origin:{x:r[0]*7,y:0},size:{width:7,height:16}};
        }}
};
const $={NSMakePoint:(x,y)=>({x,y}),NSMakeRange:(start,length)=>[start,length]};
for (const [y, expected] of [[19,[0,firstEnd]],[37,[0,firstEnd]],[70,[next,frame.text.length-next]]]) {
    assert.equal(selectMarker({x:160,y}),true);
    assert.deepEqual(body.selectedRange,expected);
}
const last=body.selectedRange;
for (const point of [{x:19,y:19},{x:170,y:19},{x:160,y:17},{x:160,y:34},
                     {x:160,y:54},{x:160,y:90}]) {
    assert.equal(selectMarker(point),false);
    assert.equal(body.selectedRange,last);
}
frame.mode='review';
let notices=0;
function updateSelection(){notices++;}
for (const kind of ['alias','business']) {
    frame.marks=[[0,5,kind]];
    body.selectedRange=last;
    assert.equal(selectMarker({x:160,y:19}),undefined);
    assert.equal(body.selectedRange,last);
    assert.equal(selectMarker({x:35,y:19}),true);
    assert.deepEqual(body.selectedRange,[0,5]);
}
assert.equal(notices,2);
''')

    def test_selection_changes_only_review_highlight_and_underline(self):
        self.assertIn("if (editing) styleReviewSelection(body,win.effectiveAppearance);", MAC)
        self.check_javascript(functions('styleReviewSelection', 'makeCopyText') + r"""
const ObjC={unwrap:value=>value};
const $=value=>value;
Object.assign($,{NSColor:{colorWithSRGBRedGreenBlueAlpha:(...rgba)=>rgba,
                         selectedTextBackgroundColor:'system',textColor:'adaptive'},
    NSBackgroundColorAttributeName:'background',NSUnderlineStyleAttributeName:'underline',
    NSUnderlineStyleThick:2,NSUnderlineColorAttributeName:'lineColor',NSNumber:{numberWithInt:value=>value},
    NSMutableDictionary:{alloc:{get init(){return {setObjectForKey(value,key){this[key]=value;}};}}}});
const view={};
for (const index of [0,1,2,3,0]) {
    styleReviewSelection(view,{bestMatchFromAppearancesWithNames:names=>names[index]});
    const style=view.selectedTextAttributes;
    assert.equal(style.underline,2);
    assert.equal(style.lineColor,'adaptive');
    assert.deepEqual(style.background,index===0?[96/255,165/255,250/255,1]:'system');
    assert.deepEqual(Object.keys(style).sort(),['background','lineColor','setObjectForKey','underline']);
}
""")

    def test_history_keeps_the_reader_at_the_same_paragraph_when_offsets_shift(self):
        self.check_javascript(functions('renderReviewFocus', 'makeCopyText') +
                              functions('historyAnchor', 'arrangeNameResults') + r'''
const before='long generated alias\nunchanged distant line\nlast line';
const after='name\nunchanged distant line\nlast line';
const oldIndex=before.indexOf('distant'), newIndex=after.indexOf('distant');
const saved={value:before,anchor:{index:oldIndex,y:400,width:800,offset:3}};
assert.equal(historyAnchor(saved,after).index,newIndex);
assert.equal(historyAnchor(saved,after).offset,3);
assert.deepEqual(historyAnchor(saved,'different paragraph count'),{y:400,offset:null});
assert.equal(historyAnchor({value:'A.',anchor:{index:1}},'🪷').index,0);
const calls=[];
let glyphBounds;
const body={selectedRange:{location:oldIndex,length:0},frame:{size:{height:800}},textContainer:{},
    textContainerOrigin:{x:20,y:18},
    layoutManager:{
        ensureLayoutForTextContainer(){calls.push('layout');},
        glyphRangeForCharacterRangeActualCharacterRange(range){return range;},
        boundingRectForGlyphRangeInTextContainer(range) {
            assert.deepEqual(range,{location:0,length:4});
            return glyphBounds;
        },
    },
    scrollRangeToVisible(range){calls.push(['reveal',range]);}};
const scroll={contentSize:{width:800,height:500},contentView:{
    bounds:{origin:{y:0},size:{height:500}},
    scrollToPoint(point){this.bounds.origin=point;calls.push(['restore',point.y]);}},
    reflectScrolledClipView(){calls.push('reflect');}};
const $={NSMakeRange:(location,length)=>({location,length}),NSMakePoint:(x,y)=>({x,y})};
const controller={};
let readingY;
function docLineY(index){assert.equal(index,newIndex);return 240;}

for (const [top,height,focus,locate,reveal] of [
    [243,18,[0,4],true,false],
    [725,18,[0,4],true,false],
    [220,18,[0,4],true,true],
    [750,18,[0,4],true,true],
    [740,18,[0,4],true,true],
    [750,18,[0,4],false,false],
    [750,18,[0,0],true,false],
]) {
    calls.length=0;
    readingY=123;
    glyphBounds={origin:{y:top-body.textContainerOrigin.y},size:{height}};
    renderReviewFocus({focus,locate,text:after},saved);
    const range={location:focus[0],length:focus[1]-focus[0]};
    assert.deepEqual(body.selectedRange,range);
    const expected=['layout',['restore',243],'reflect'];
    if (reveal) expected.push(['reveal',range]);
    assert.deepEqual(calls,expected);
    assert.equal(readingY,null);
}
''')

    def test_business_and_skipped_marks_describe_the_visible_original(self):
        self.check_javascript(functions('text', 'readFrame').split('var app=')[0] +
                              functions('financeSelection', 'explainReviewCopy') +
                              functions('reviewColorLegend', 'makeHint') + r'''
const frame={text:'Example text',marks:[[0,7,'business'],[8,12,'excepted']]};
let colviaLanguage='en';
assert.equal(selectionCaption(frame,0,7),'Business details · Original visible · Line 1 selected');
assert.equal(selectionCaption(frame,8,12),'Skipped in batch, still visible · Line 1 selected');
assert.match(reviewColorLegend(),/yellow: amounts and business details/);
assert.doesNotMatch(reviewColorLegend(),/comparison/);
colviaLanguage='ko';
assert.equal(selectionCaption(frame,0,7),'업무 정보 · 원문 보임 · 본문 1행 선택');
assert.equal(selectionCaption(frame,8,12),'일괄 처리에서 뺀 원문 · 본문 1행 선택');
assert.match(reviewColorLegend(),/노랑 금액·업무 정보/);
assert.doesNotMatch(reviewColorLegend(),/이름 비교/);
''')

    def test_identical_preview_transitions_capture_the_old_viewport(self):
        self.check_javascript(functions('handle', 'run') + r'''
const saved={mode:'approved',text:'saved copy'};
const confirmation={mode:'clipboard',text:saved.text};
const anchor={y:200,index:54,width:500,offset:3};
const captured=[];
const sidebarPages=new Map(), isSheetMode=()=>false, closeAux=()=>{};
const isCopyPreview=mode=>mode==='approved' || mode==='clipboard';
let frame=saved,renderedCopy=frame,pendingSelection=null,approvedText=null,reply;
function documentAnchor(){return anchor;}
function paint(f,position){captured.push(position);renderedCopy=f;}
function present(){reply={action:'cancel'};}
handle(confirmation);
handle(saved);
handle({...saved,title:'Same text in a different saved copy'});
handle({...saved,text:'another copy'});
handle({mode:'review',text:'another copy'});
assert.deepEqual(captured,[anchor,anchor,null,null,null]);
''')
