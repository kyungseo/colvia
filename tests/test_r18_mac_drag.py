"""Headless regression checks for native text tracking from a prior selection."""

import shutil
import subprocess
import unittest

from test_r17_darwin_copy_review import MAC, functions


@unittest.skipUnless(shutil.which('node'), 'requires a local JavaScript interpreter')
class MacDragTests(unittest.TestCase):
    def check_javascript(self, code):
        result = subprocess.run(
            ['node', '-'], input="const assert=require('node:assert/strict');\n" + code,
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_slow_drag_tracks_a_new_selection_in_each_review_text_view(self):
        start = MAC.index("ObjC.registerSubclass({\n    name:'ColviaLocalCopyText'")
        methods = MAC[start:MAC.index('var controller=', start)]
        self.check_javascript(
            functions('allowsBodySelection', 'choose') +
            functions('insideSelection', 'activatePlace') +
            functions('selectResultRow', 'answerAux') +
            'function registerTextView(ObjC) {\n' + methods + '}\n' + r"""
const text='금액 350,000,000원';
const first=text.indexOf('350'), last=text.indexOf('원');
const initial={location:first,length:last-first+1};
const selected=(from,to)=>({location:Math.min(from,to),length:Math.abs(to-from)});
const point=index=>({x:20+7*index+1,y:19});
const win={windowNumber:7}, status={};
const $=()=>null;
$.NSMakeRange=(location,length)=>({location,length});
$.NSMakePoint=(x,y)=>({x,y});
let body, frame, aux, reply, methods, pickingFile=false, running=true;
let frameOpenedAt=1, guideTag=-1, marked=false;
const actions=[], nativeStarts=[], moves=[];
function markedInput(){return marked;}
function updateSelection(){}
function canUseAux(){return true;}
function canUseMain(){return true;}
function runAction(id){actions.push([id,body.selectedRange]);}
function clearSelection(){throw Error('unexpected clear');}
function makeView() {
    return {selectedRange:initial,string:text,textContainer:{containerSize:{width:300}},
        textContainerOrigin:{x:20,y:18},
        isEqual(other){return other===this;},
        convertPointFromView(p){return p;},
        characterIndexForInsertionAtPoint(p){return Math.max(0,Math.floor((p.x-20)/7));},
        layoutManager:{
            numberOfGlyphs:text.length,
            ensureLayoutForTextContainer(){},
            glyphIndexForPointInTextContainer(){return 0;},
            lineFragmentRectForGlyphAtIndexEffectiveRange(){
                return {origin:{x:0,y:0},size:{width:300,height:16}};
            },
            characterIndexForGlyphAtIndex(){return 0;},
            glyphRangeForCharacterRangeActualCharacterRange(range){return range;},
            boundingRectForGlyphRangeInTextContainer(range) {
                return {origin:{x:range.location*7,y:0},size:{width:7,height:16}};
            },
        }};
}
const ObjC={
    unwrap:value=>value,
    registerSubclass(spec){methods=spec.methods;},
    super(view){return {mouseDown(event){
        nativeStarts.push({...view.selectedRange});
        // Model the observed AppKit threshold for starting a text move.
        if (event.hold>=300 && event.from!==event.to && !event.modifierFlags &&
            event.clickCount===1 && selectionInsertion(event.locationInWindow,view)!==null) {
            moves.push(view.selectedRange);
            return;
        }
        if (event.clickCount>1 || event.modifierFlags) return;
        view.selectedRange=selected(event.from,event.to);
    }};},
};
registerTextView(ObjC);
function configure(mode) {
    actions.length=nativeStarts.length=moves.length=0;
    reply=null;
    body=makeView();
    frame={mode:mode==='batch' ? mode : 'review',text,status:'',
           actions:mode==='batch' ? [['skip']] : [['options']],marks:[[first,last+1,'amount']]};
    aux=mode==='nameHits' ? {body:makeView(),frame:{mode,text},panel:null} : null;
    return aux ? aux.body : body;
}
function mouse(view, from, to, extra={}) {
    methods['mouseDown:'].implementation.call(view,{
        type:1,clickCount:1,modifierFlags:0,windowNumber:7,timestamp:2,
        locationInWindow:point(from),from,to,hold:400,...extra
    });
}

for (const mode of ['review','batch','nameHits']) {
    for (const [from,to] of [[first,last],[last,first],[first+4,first+7],[first+4,last+1],[0,first]]) {
        const view=configure(mode);
        mouse(view,from,to);
        assert.deepEqual(moves,[]);
        assert.deepEqual(nativeStarts,[from===0 ? initial : selected(from,from)]);
        assert.deepEqual(view.selectedRange,selected(from,to));
        assert.deepEqual(actions,mode==='review' ? [['options',selected(from,to)]] : []);
        if (aux) assert.deepEqual(resultSelection(aux),[Math.min(from,to),Math.max(from,to)]);
    }

    const view=configure(mode);
    mouse(view,first+4,first+4);
    assert.deepEqual(nativeStarts,[selected(first+4,first+4)]);
    assert.deepEqual(view.selectedRange,mode==='review' ? initial : selected(0,text.length));
    assert.deepEqual(actions,mode==='review' ? [['options',initial]] : []);

    for (const extra of [{modifierFlags:0x20000},{modifierFlags:0x100000},{clickCount:2}]) {
        const view=configure(mode);
        mouse(view,first,last,extra);
        assert.deepEqual(nativeStarts,[initial]);
        assert.deepEqual(actions,[]);
    }
    for (const extra of [{timestamp:0.9},{windowNumber:8}]) {
        const view=configure(mode);
        mouse(view,first,last,extra);
        assert.deepEqual(nativeStarts,[]);
        assert.deepEqual(view.selectedRange,initial);
        assert.deepEqual(actions,[]);
    }

    const gutter=configure(mode);
    mouse(gutter,first,first,{locationInWindow:{...point(first),y:0}});
    assert.deepEqual(nativeStarts,[initial]);
}
const view=configure('review');
marked=true;
mouse(view,first,last);
assert.deepEqual(nativeStarts,[]);
marked=false;
methods['rightMouseDown:'].implementation.call(view,{locationInWindow:point(first)});
assert.deepEqual(actions,[['options',initial]]);
assert.equal(methods['writeSelectionToPasteboard:types:'].implementation.call(view),false);
assert.equal(methods['menuForEvent:'].implementation.call(view),null);
"""
        )

    def test_batch_mark_changes_invalidate_body_reuse_and_draw_label_colors(self):
        self.check_javascript(
            functions('isCopyPreview', 'stableSidebarGroup') +
            functions('makeCopyText', 'copyApproved') + r"""
const marked={mode:'batch',text:'[제외] 합성\n[원문 표시] 합성',
    marks:[[0,4,'excepted'],[8,15,'disclosed']]};
const old={...marked,marks:[]};
assert(keepsCopyBody(old,old));
assert(!keepsCopyBody(old,marked));
assert(!keepsCopyBody(marked,old));
const rendered=[];
const textStorage={length:marked.text.length,
    addAttributeValueRange(key,value,range){rendered.push([key,value,range]);}};
const view={textStorage,textContainer:{}};
const ObjC={unwrap:value=>value};
const $={NSMakeRect:()=>null,NSMakeSize:()=>null,NSMakeRange:(start,size)=>[start,size],
    ColviaLocalCopyText:{alloc:{initWithFrame(){return view;}}},
    NSFont:{systemFontOfSize(){},boldSystemFontOfSize(){}},
    NSColor:new Proxy({}, {get:(_,name)=>({colorWithAlphaComponent:alpha=>[name,alpha]})}),
    NSMutableParagraphStyle:{alloc:{init:{}}},
    NSNumber:{numberWithInt:value=>value},
    NSBackgroundColorAttributeName:'background'};
const scroll={contentSize:{width:700,height:300}};
makeCopyText(scroll,marked,false,true,false);
assert.deepEqual(rendered.filter(entry=>entry[0]==='background'),[
    ['background',['systemPurpleColor',0.26],[0,4]],
    ['background',['systemRedColor',0.26],[8,7]],
]);
assert.equal(scroll.documentView,view);
"""
        )
