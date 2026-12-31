"""Headless checks of the native copy window's navigation logic."""

from ast import literal_eval, parse
from pathlib import Path
import shutil
import subprocess
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'src/colvia/platforms/darwin_copy_review.py'
MAC = literal_eval(parse(SOURCE.read_text()).body[1].value)


def source_between(first, following):
    start = MAC.index(f'function {first}(')
    return MAC[start:MAC.index(f'function {following}(', start + 1)]


@unittest.skipUnless(shutil.which('node'), 'requires a local JavaScript interpreter')
class DarwinCopyNavigationTests(unittest.TestCase):
    def check_javascript(self, source, *, parse_only=False):
        command = ['node', '--check', '-'] if parse_only else ['node', '-']
        probe = source if parse_only else "const assert=require('node:assert/strict');\n" + source
        result = subprocess.run(command, input=probe, text=True, capture_output=True, timeout=10)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_review_copy_explains_restriction_without_changing_selection(self):
        self.assertIn("explainReviewCopy(this);", MAC)
        self.check_javascript(source_between('explainReviewCopy', 'setSelectionStatus')
                              + source_between('showSelectionNotice', 'updateSelection') + r"""
        let running=true, reply=null, aux=null, frame={mode:'review'}, ko=true;
        const body={isEqual:other=>other===body}, status={stringValue:'prior'};
        const selectionNotice=null, ObjC={unwrap:s=>s}, text=(k,e)=>ko?k:e;
        explainReviewCopy(body);
        assert.match(status.stringValue,/검토 중에는 복사할 수 없습니다/);
        ko=false;
        explainReviewCopy(body);
        assert.match(status.stringValue,/after you create the local copy/);
        status.stringValue='other';
        explainReviewCopy({isEqual:()=>false});
        aux={}; explainReviewCopy(body);
        aux=null; frame.mode='approved'; explainReviewCopy(body);
        assert.equal(status.stringValue,'other');
        """)

    def test_native_program_parses(self):
        self.check_javascript(MAC, parse_only=True)

    def test_supporting_actions_keep_nonreview_decisions_anchored(self):
        self.check_javascript(source_between('footerLayout', 'arrange') + r"""
        function place(width, items) {
            const result=footerLayout(items.map(([id,w],i) => [id,i,w]),width);
            const boxes=Object.fromEntries(result.boxes.map(([i,x,y,w]) => [items[i][0],{x,y,w}]));
            assert.equal(Object.keys(boxes).length,items.length);
            for (const b of Object.values(boxes)) {
                assert(b.x>=20 && b.x+b.w<=width-20 && b.y+32<=result.top);
                for (const other of Object.values(boxes)) {
                    if (b!==other && b.y===other.y)
                        assert(b.x+b.w<=other.x || other.x+other.w<=b.x);
                }
            }
            return boxes;
        }
        for (const width of [650,799,800,1120]) {
            const review=place(width,[['approve',162],['cancel',82]]);
            assert.deepEqual(review.approve,{x:width-182,y:12,w:162});
            assert.deepEqual(review.cancel,{x:20,y:12,w:82});
            const saved=place(width,[['copy',180],['reviewSave',174],['cancel',82]]);
            for (const id of ['copyNow','save']) {
                const confirmation=place(width,[['editAgain',137],['reviewVisible',160],[id,158],['back',115]]);
                assert.equal(confirmation.editAgain.y,confirmation.reviewVisible.y);
                assert(confirmation.editAgain.x<confirmation.reviewVisible.x);
                assert.equal(confirmation[id].x+confirmation[id].w,width-20);
                assert.equal(confirmation[id].y,review.approve.y);
                assert(confirmation[id].y<saved.copy.y && confirmation[id].y<saved.reviewSave.y);
            }
            const batch=place(width,[['skip',224],['back',171],['applyOne',190],['applyAll',193]]);
            assert.equal(batch.back.y,batch.applyAll.y);
            assert.equal(batch.applyOne.y,batch.applyAll.y);
        }
        """)

    def test_review_toolbar_has_fixed_slots_and_predictable_overflow(self):
        self.check_javascript(source_between('reviewToolRows','currentSearch') + r"""
        const ids=reviewToolIds();
        for (const width of [500,594,595,650,754,794,840,1120]) {
            const {slots,moved,more,query,label,bottom}=toolbarLayout(width,400);
            assert.deepEqual([...Object.keys(slots),...moved].sort(),ids.slice().sort());
            assert.equal(new Set(moved).size,moved.length);
            assert.equal(Boolean(more),moved.length>0);
            const boxes=Object.values(slots).concat(more ? [more] : []);
            for (const box of boxes) {
                const [x,y,w,h]=box;
                assert(x>=20 && x+w<=width-20 && y>=bottom && y+h<=400);
                for (const current of boxes) {
                    if (box!==current && y===current[1])
                        assert(x+w<=current[0] || current[0]+current[2]<=x);
                }
            }
            assert(query[2]>=120 && query[0]+query[2]<label[0]);
            assert(slots.nextName && slots.undo);
            if (width>=700) assert(label[0]+label[2]<=slots.searchOriginal[0]);
            else assert(slots.searchOriginal[1]+slots.searchOriginal[3]<query[1]);
        }
        const narrow=toolbarLayout(650,400), wide=toolbarLayout(1120,400);
        for (const id of ['undo','redo']) assert.deepEqual(narrow.slots[id],wide.slots[id]);
        assert.deepEqual(wide.moved,['returnSearch','nextCheck']);
        assert(wide.slots.names && wide.slots.nextName);
        for (const id of ['options','nextMatch']) assert(!ids.includes(id));
        assert.equal(wide.bottom,324);
        """)

    def test_only_same_current_navigation_id_may_bypass_the_rapid_action_gate(self):
        self.check_javascript(source_between('permitsGesture','rememberDecision') + r"""
        const navigationIds=['previous','next','nextOpen','nextCheck','nextName','nextMatch','returnSearch'];
        let frameOpenedAt=2, sameReview=true, lastDecision={id:'next',mode:'review',when:1.8};
        const gesture=(when,fields={})=>({when,repeat:false,escape:false,window:5,...fields});
        assert(permitsGesture('next','review',gesture(1.9,{repeat:true}),5));
        assert(permitsGesture('next','review',gesture(2.1),5));
        for (const id of ['previous','nextName','cancel','approve','undo','search'])
            assert(!permitsGesture(id,'review',gesture(2.1),5));
        assert(!permitsGesture('next','review',gesture(1.8),5));
        assert(!permitsGesture('next','review',gesture(2.1,{window:7}),5));
        assert(!permitsGesture('next','nameHits',gesture(2.1,{repeat:true}),5));
        sameReview=false;
        assert(!permitsGesture('next','review',gesture(2.1,{repeat:true}),5));
        assert(permitsGesture('cancel','review',gesture(2.1,{escape:true,window:0}),5));
        assert(!permitsGesture('cancel','review',gesture(2.1,{escape:true,repeat:true}),5));
        assert(!permitsGesture('cancel','review',gesture(1.9,{escape:true}),5));
        assert(permitsGesture('approve','review',gesture(2.3),5));
        const currentSearch=()=>'searchOriginal';
        for(const id of ['undo','redo','search','searchOriginal','repeatSearch']) {
            const key={type:10,window:0};
            lastDecision={id:id==='repeatSearch'?currentSearch():id,mode:'review',when:2};
            for (let i=1;i<=3;i++) {
                frameOpenedAt=lastDecision.when+0.02;
                assert(!permitsGesture(id,'review',gesture(lastDecision.when+0.01,key),5));
                const when=2+i*0.2;
                assert(permitsGesture(id,'review',gesture(when,key),5));
                assert(!permitsGesture(id,'review',gesture(when,{...key,repeat:true}),5));
                assert(!permitsGesture('approve','review',gesture(when,key),5));
                lastDecision.when=when;
            }
        }
        lastDecision=null;
        assert(!permitsGesture('next','review',gesture(2.1,{repeat:true}),5));
        """)

    def test_find_shortcuts_and_native_undo_route_through_current_authority(self):
        self.check_javascript(source_between('currentSearch','toolCaption')+
                              source_between('inputUndoManager','addReviewCommand')+r"""
        let frame={mode:'review',findOriginal:true}, running=true, reply=false, aux=null, pickingFile=false;
        let value='example', last=[], composing=false, editing=false;
        const editor={isNil:()=>!editing,isEqual:r=>r===editor,
            undoManager:{isNil:()=>false,canUndo:true,canRedo:false,
                get undo() { last.push('native undo'); }}};
        const query={currentEditor:editor};
        const win={firstResponder:editor,makeFirstResponder(view) {assert.equal(view,query);last.push('focus');}};
        const copyMenuItems=['focusSearch','repeatSearch','undo','redo'].map((id,tag)=> {
            const native={tag,isEqual(sender){return sender===native;}};
            return {id,native};
        });
        function use(i) {chooseReviewCommand(copyMenuItems[i].native);}
        function canUseMain(){return true;}
        function canRunAction(id){return ['searchOriginal','search','undo','redo'].includes(id);}
        function markedInput(){return composing;}
        function currentQuery(){return value;}
        function runAction(id){last.push(id);}
        use(0); use(1);
        frame.findOriginal=false;
        use(1);
        value=' '; use(1);
        use(2);
        editing=true;
        use(2); use(3);
        composing=true;
        use(0); use(1); use(2);
        composing=false; aux={};
        use(0); use(2);
        aux=null; reply=true;
        use(1);
        reply=false;
        chooseReviewCommand({tag:0});
        assert.deepEqual(last,['focus','searchOriginal','search','focus','undo','native undo']);
        """)

    def test_repeated_pointer_activation_never_reaches_copy_or_save(self):
        handlers=source_between('repeatedClick','label').split('ObjC.registerSubclass',1)[0]
        self.check_javascript(handlers + r"""
        let frame, reply, aux=null, status={}, answerCalls=[], opens=0, click={type:1,clickCount:2};
        let running=true, pickingFile=false, frameOpenedAt=0, lastDecision=null;
        const button={tag:0,isEqual:s=>s===button}, controls=[button], win={windowNumber:7};
        const app={get currentEvent() {return {...click,timestamp:1,windowNumber:7,isNil:()=>false};}};
        const body={string:'synthetic'};
        const ObjC={unwrap:s=>s};
        function $(value) {return value;}
        $.NSSavePanel={get savePanel() {opens++; return {runModal:0};}};
        function answer(id,value) {answerCalls.push([id,value]);}
        function text(ko,en) {return en;}
        for (const id of ['copyNow','save','copyPath']) {
            frame={mode:{copyNow:'clipboard',save:'restored',copyPath:'location'}[id],
                actions:[[id,id]],text:'synthetic'};
            for (const type of [1,2]) {
                click={type,clickCount:2};
                choose(button);
            }
        }
        assert.equal(opens,0);
        assert.deepEqual(answerCalls,[]);
        frame={mode:'clipboard',actions:[['copyNow','Copy']],text:'synthetic'};
        click={type:2,clickCount:1};
        choose(button);
        assert.deepEqual(answerCalls,[['copyNow','']]);
        body.string='changed';
        choose(button);
        assert.equal(answerCalls.length,1);
        frame={mode:'restored',actions:[['save','Save']],text:'synthetic'};
        choose(button);
        assert.equal(opens,1);
        assert.equal(answerCalls.length,1);
        """)

    def test_same_read_only_text_remains_attached_until_replacement_is_ready(self):
        self.check_javascript(source_between('isCopyPreview','copyApproved')
                              .split('var approvedText',1)[0] + r"""
        const frame={mode:'clipboard',text:'synthetic',marks:[],actions:[['copyNow','Copy'],['cancel','Back']]};
        let heading,hint,status,controls,controlWidths,previousList,query,queryText,hintScroll,hintHost;
        let recentMode='approved', recentY=170, movedTo, root, detached=false;
        let renderedCopy={...frame,mode:'approved'};
        const controller={}, view={addSubview(child) {if (child===scroll) assert(detached);}};
        const body={frame:{size:{height:500}},textContainer:{},
            layoutManager:{ensureLayoutForTextContainer() {}}};
        const scroll={contentSize:{height:250},
            contentView:{scrollToPoint(point) {movedTo=point.y;}},
            reflectScrolledClipView() {},
            get removeFromSuperview() {assert.notEqual(root,view); detached=true;}};
        root={bounds:{size:{width:840,height:610}}};
        const win={get contentView() {return root;},set contentView(next) {
            assert(detached);
            root=next;
        },makeFirstResponder() {}};
        function label() {return {};}
        function makeHint() {return {caption:{},clip:{},host:{}};}
        function text(ko,en) {return en;}
        function arrange() {assert.notEqual(root,view);}
        function $() {return null;}
        $.NSScreen={mainScreen:{visibleFrame:{size:{width:1120,height:795}}}};
        $.NSView={alloc:{initWithFrame() {return view;}}};
        $.NSButton={buttonWithTitleTargetAction() {return {frame:{size:{width:120}}};}};
        $.NSColor={controlAccentColor:'accent'};
        $.NSMakePoint=(x,y)=>({x,y});
        paint(frame);
        assert.equal(root,view);
        assert.equal(win.title,'Preview your copy');
        assert.equal(movedTo,170);
        assert.equal(renderedCopy,frame);
        """)

    def test_approval_after_editing_restores_only_the_identical_saved_copy(self):
        self.check_javascript(source_between('isCopyPreview','updateSidebar') + r"""
        const saved={mode:'approved',text:'saved copy',title:'Preview',marks:[],actions:[]};
        let prior={...saved,mode:'review',text:'unsaved draft'};
        let anchor={y:173,index:54,offset:2,width:720}, restored=[];
        let approvedReading={value:saved.text,anchor};
        let renderedCopy=prior, recentMode='review', recentY=404;
        let heading,hint,status,controls,controlWidths,previousList,query,queryText,body,scroll;
        const view={bounds:{size:{width:800,height:660}},addSubview(){}};
        const win={contentView:view,makeFirstResponder(){}};
        const $=Object.assign(()=>null,{NSScreen:{mainScreen:{visibleFrame:{size:view.bounds.size}}},
            NSView:{alloc:{initWithFrame:()=>({...view})}},
            NSScrollView:{alloc:{initWithFrame:()=>({contentSize:{height:300}})}},
            NSColor:{labelColor:'label'},NSMakeRect:(...r)=>r});
        function makeCopyText(){return {delegate:null};}
        function label(){return {};}
        function text(ko,en){return en;}
        function arrange(){}
        function restoreDocumentAnchor(position){restored.push(position);}
        paint(saved);
        assert.deepEqual(restored,[anchor]);
        assert.equal(renderedCopy,saved);
        renderedCopy=prior;
        paint({...saved,text:'different copy'});
        assert.deepEqual(restored,[anchor]);
        assert.equal(approvedReading,null);
        """)

    def test_visible_place_tracks_exact_selection_without_revealing_or_scrolling(self):
        self.check_javascript(source_between('markSelectedPlace','selectionCaption')+r"""
        let visiblePlaces=[];
        const $={NSColor:{selectedTextBackgroundColor:1,clearColor:0}};
        function text(ko,en){return en;}
        const a={cell:{}},b={cell:{}};
        const rows=[{first:1,end:4,button:a},{first:5,end:9,button:b}];
        markSelectedPlace(1,4);
        visiblePlaces=rows;
        markSelectedPlace(1,4);
        assert(a.accessibilitySelected && !b.accessibilitySelected);
        assert.equal(a.cell.backgroundColor,1);
        markSelectedPlace(5,9);
        assert(b.accessibilitySelected && !a.accessibilitySelected);
        assert.equal(a.cell.backgroundColor,0);
        assert.equal(b.accessibilityValueDescription,'Selected');
        for (const pair of [[5,5],[5,7],[20,24]]) {
            markSelectedPlace(...pair);
            assert(!a.accessibilitySelected && !b.accessibilitySelected);
        }
        """)

    def test_selection_caption_and_buttons_are_local_bilingual_and_report_only_location(self):
        self.check_javascript(source_between('markSelectedPlace','insideSelection')+
                              source_between('selectionWidths','syncReviewToolbar')+
                              source_between('canRunAction','runAction')+r"""
        let visiblePlaces=[];
        let language='ko', width=610;
        const frame={mode:'review',text:'𐐀\r\nprivate marker\nmasked line',marks:[[4,18,'alias']],
            groups:[['private group',[[4,18,'private row']]]],actions:[['options','Change this…']]};
        let running=false, layingOut=false;
        const body={selectedRange:{location:0,length:0}};
        const editSelection={fittingSize:{width:108}}, nextSelection={hidden:true,fittingSize:{width:160}};
        const status={}, $={NSMakeRect:(...box)=>box,NSMakePoint:(x,y)=>[x,y]};
        const ObjC={unwrap:value=>value};
        const selectionNotice={bounds:{size:{width:450}},contentView:{scrollToPoint(){}},
            reflectScrolledClipView(){}}, selectionNoticeHost={};
        function text(ko,en){return language==='ko' ? ko : en;}
        function actionIndex(id){return frame.actions.findIndex(action=>action[0]===id);}
        function labelHeight(field,w){return Math.max(1,Math.ceil(field.stringValue.length*7/w))*18;}
        updateSelection();
        assert.equal(editSelection.enabled,false);
        assert.equal(canRunAction('options'),false);
        assert.equal(status.stringValue,'바꿀 글을 드래그하거나 강조된 글을 클릭하세요.');
        body.selectedRange={location:4,length:14};
        updateSelection('변경했습니다.');
        assert.equal(status.stringValue,'변경했습니다. · 가명 · 본문 2행 선택');
        assert.equal(editSelection.enabled,true);
        assert.equal(canRunAction('options'),true);
        assert.equal(layoutSelection(22,width,110),58);
        const right=editSelection.frame[0]+editSelection.frame[2];
        language='en';
        updateSelection('Change canceled.');
        assert.equal(status.stringValue,'Change canceled. · Alias · Line 2 selected');
        assert.equal(editSelection.accessibilityHelp,'Alias · Line 2 selected');
        assert.equal(selectionCaption(frame,6,23),'Lines 2–3 selected');
        assert.equal(selectionCaption(frame,5,9),'Line 2 selected');
        assert.equal(selectionCaption(frame,0,0),'Drag over text or click a highlight to change it.');
        nextSelection.hidden=false;
        layoutSelection(22,width,110);
        assert.equal(editSelection.frame[0]+editSelection.frame[2],right);
        assert.equal(nextSelection.frame[0]+nextSelection.frame[2]+8,editSelection.frame[0]);
        assert(!status.stringValue.includes('private'));
        frame.groups.push(['Also private', [
            [4,9,'Line 2 · Amount to check in context “private”'],
            [12,18,'Line 2 · Percentage to check in context “marker”']
        ]]);
        assert.equal(selectionCaption(frame,4,9),'Amount · Line 2, character 1');
        assert.equal(selectionCaption(frame,12,18),'Percentage · Line 2, character 9');
        layoutSelection(22,width,110);
        assert.equal(layoutSelection(22,width,110),58);
        updateSelection('Longer notice '.repeat(60));
        assert.equal(editSelection.frame[1],62);
        assert(selectionNoticeHost.frame[3]>selectionNotice.frame[3]);
        frame.actions=[];
        updateSelection();
        assert.equal(editSelection.enabled,false);
        assert.equal(canRunAction('options'),false);
        """)
        self.assertIn("addReviewCommand(edit,'options'", MAC)
        self.assertIn("addReviewCommand(view,'nextMatch'", MAC)

    def test_history_locates_its_mark_and_search_return_restores_the_reading_offset(self):
        self.check_javascript(source_between('renderReviewFocus','makeCopyText') + r"""
        let readingY=250, oldY=77, recentFocus=[2,5], actions=[];
        const range={location:2,length:3};
        const body={selectedRange:range,textContainer:{},frame:{size:{height:900}},
            layoutManager:{ensureLayoutForTextContainer(){}},
            scrollRangeToVisible(r){actions.push(['range',r]);}};
        const scroll={contentSize:{height:400},contentView:{scrollToPoint(p){actions.push(['scroll',p.y]);}},
            reflectScrolledClipView(){}};
        const status={}, controller={}, $={NSMakePoint:(x,y)=>({x,y}),NSMakeRange:(location,length)=>({location,length})};
        function updateSelection(){}
        renderReviewFocus({focus:[2,5],locate:true});
        assert.equal(body.selectedRange,range);
        assert.deepEqual(actions,[['scroll',77],['range',range]]);
        assert.equal(readingY,null);
        actions=[]; readingY=250;
        renderReviewFocus({focus:[2,2],locate:true});
        assert.deepEqual(actions,[['scroll',250]]);
        assert.deepEqual(body.selectedRange,{location:2,length:0});
        assert.equal(readingY,null);
        function docLineY(at){return 50+at;}
        actions=[];
        renderReviewFocus({focus:[20,20],locate:true});
        assert.deepEqual(actions,[['scroll',70]]);
        assert.deepEqual(body.selectedRange,{location:20,length:0});
        """)

    def test_unchanged_review_keeps_scrollable_body_and_sidebar_page(self):
        self.check_javascript(source_between('isCopyPreview','paint') + r"""
        const review={mode:'review',text:'synthetic',marks:[[0,3,'alias']]};
        assert(keepsCopyBody(review,{...review,marks:[[0,3,'alias']],status:'different'}));
        assert(!keepsCopyBody(review,{...review,marks:[[0,3,'warning']]}));
        assert(!keepsCopyBody(review,{...review,text:'changed'}));
        assert(!keepsCopyBody(review,{...review,mode:'names'}));
        assert(!keepsCopyBody({...review,mode:'original'},{...review,mode:'original'}));
        assert(!keepsCopyBody({...review,mode:'approved'},{...review,mode:'confirmSave'}));
        assert(keepsCopyBody({...review,mode:'approved'},{...review,mode:'clipboard'}));
        const groups=Array.from({length:35}, (_,i) => ['Group',[ [i*2,i*2+1,'Place'] ]]);
        assert.equal(sidebarTarget(groups,[6,7],[6,7],true,false,3,true),null);
        assert.equal(sidebarTarget(groups,[6,6],[6,7],true,false,3,false),null);
        assert.equal(sidebarTarget(groups,[6,6],[9,10],true,true,3,true),null);
        assert.equal(sidebarTarget(groups,[62,63],[6,7],true,false,3,true),null);
        assert.equal(sidebarTarget(groups,[63,64],[6,7],true,false,3,true),null);
        assert.deepEqual(sidebarTarget(groups,[62,62],[62,63],false,false,31,false),[-1,30,0]);
        """)
