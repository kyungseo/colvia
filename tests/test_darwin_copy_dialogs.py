"""Verify the macOS sheet and results logic without starting AppKit."""

from ast import literal_eval, parse
from pathlib import Path
import shutil
import subprocess
import unittest


SOURCE = Path(__file__).resolve().parents[1] / 'src/colvia/platforms/darwin_copy_review.py'
MAC = literal_eval(parse(SOURCE.read_text()).body[1].value)


def functions(first, after):
    start = MAC.index(f'function {first}(')
    return MAC[start:MAC.index(f'function {after}(', start + 1)]


@unittest.skipUnless(shutil.which('node'), 'requires a local JavaScript interpreter')
class DarwinCopyDialogTests(unittest.TestCase):
    def run_js(self, code, *, parse_only=False):
        args = ['node', '--check', '-'] if parse_only else ['node', '-']
        source = code if parse_only else "const assert=require('node:assert/strict');\n" + code
        result = subprocess.run(args, input=source, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_program_parses_and_routes_only_designated_modal_steps(self):
        self.run_js(MAC, parse_only=True)
        self.run_js(functions('isSheetMode', 'selectResultRow') + r"""
        const modes=['discard','reveal','policy','confirmKeep','confirmSave','original','names'];
        assert(modes.every(isSheetMode));
        assert(['nameHits','batch','clipboard','review','approved','choices','write'].every(mode=>!isSheetMode(mode)));
        const steps=[['back','Back'],['cancel','Cancel'],['save','Save']];
        assert.equal(safeAuxExit({mode:'names',actions:steps}),'cancel');
        for (const mode of modes.slice(0,-1)) assert.equal(safeAuxExit({mode,actions:steps}),'back');
        assert.equal(safeAuxExit({mode:'original',actions:[['cancel','Cancel']]}),'cancel');
        assert.throws(()=>safeAuxExit({mode:'reveal',actions:[['revealOnce','Reveal']]}));
        assert.deepEqual(namesLineRange('𐐀 가\r\n항목\t다음\n',2),[6,2]);
        assert.deepEqual(namesLineRange('𐐀 가\r\n항목\t다음\n',3),[9,2]);
        assert.deepEqual(namesLineRange('One\t\nThree',2),[4,0]);
        assert.equal(namesLineRange('One',0),null);
        assert.equal(namesLineRange('One',3),null);
        """)

    def test_names_retry_keeps_one_sheet_and_selects_the_reported_line(self):
        self.run_js(functions('namesLineRange','selectResultRow') +
                    functions('focusNameError','docLineY') +
                    functions('attachAuxSheet','showNameResults') + r"""
        let aux=null, reply=null, running=false, shown=true, frameOpenedAt=0;
        function eventTime(){return 1;}
        let begin=0,end=0,orderOut=0,focus=null,selected=null,revealed=null,layout=0;
        const hostBody={selection:[7,13],y:187};
        const old={isNil:()=>false};
        const view={bounds:{size:{width:800,height:600}}};
        const panel={contentView:view,orderOut(){orderOut++;},makeFirstResponder(w){focus=w;}};
        const input={string:'',set selectedRange(r){selected=r;},scrollRangeToVisible(r){revealed=r;}};
        const win={contentView:view, firstResponder:old,
            beginSheetCompletionHandler(p,cb){assert.equal(p,panel);assert.equal(typeof cb,'function');begin++;},
            endSheet(p){assert.equal(p,panel);end++;}, makeFirstResponder(w){focus=w;}};
        const app={run:null}, controller={};
        const ObjC={unwrap:x=>x};
        function $(value) {return value===undefined ? null : value;}
        $.NSMakeRect=(...v)=>v;
        $.NSMakeRange=(...v)=>v;
        $.NSPanel={alloc:{initWithContentRectStyleMaskBackingDefer(){return panel;}}};
        function text(ko,en){return en;}
        function toolCaption(id){assert.equal(id,'names');return 'Find names or text';}
        function makeAuxView(f,v,b,p) {return {frame:f,view:v,panel:p,responder:old,
            status:{},heading:{},hint:{},controls:[]};}
        function layoutSheet(o) {layout++;}
        function makeCopyText(s,f,editable,selectable,editing) {
            assert(editable && selectable && !editing);
            input.string=f.text;
            return input;
        }
        const prefill='Before\nPrevious';
        let visits=0;
        Object.defineProperty(app,'run',{get(){
            assert.equal(aux.body,input);
            if (visits++===0) {
                assert.equal(input.string,prefill);
                assert.deepEqual(selected,[prefill.length,0]);
            } else assert.equal(input.string,'First\tSecond\nThird');
            input.string='First\tSecond\nThird';
            reply={action:'lookUp',text:input.string};
        }});
        const names={mode:'names',title:'Input',hint:'One per line',text:prefill,
            actions:[['lookUp','Search'],['cancel','Close']]};
        showSheet(names);
        assert.equal(input.accessibilityLabel,'Find names or text');
        const originalAux=aux;
        showSheet({...names,text:'Different prefill',status:'Check line 2',errorLine:2});
        assert.equal(aux,originalAux);
        assert.equal(aux.body.string,'First\tSecond\nThird');
        assert.equal(aux.status.stringValue,'Check line 2');
        assert.equal(input.accessibilityHelp,'Check line 2');
        assert.deepEqual(selected,[6,6]);
        assert.deepEqual(revealed,[6,6]);
        assert.deepEqual(hostBody,{selection:[7,13],y:187});
        assert.equal(layout,2);
        assert.equal(begin,1);
        closeAux();
        assert.equal(aux,null);
        assert.equal(end,1);
        assert.equal(orderOut,1);
        assert.equal(focus,old);
        """)

    def test_sheet_rejects_stale_and_repeated_activations_before_save(self):
        self.run_js(functions('repeatedClick','choose') +
                    functions('resultSelection','makeAuxControls') +
                    functions('attachAuxSheet','waitAux') + r"""
        let aux=null, reply=null, running=true, stops=0, picks=0, attached=true;
        let letsSave=false, focused=null, order=[], lastDecision=null, frameOpenedAt=4, layouts=0;
        function layoutSheet(){layouts++;}
        let event={isNil:()=>false,type:2,clickCount:2,windowNumber:19,timestamp:5};
        const app={get currentEvent(){return event;},stop(){stops++;}};
        const win={windowNumber:5,get attachedSheet(){return {isNil:()=>!attached};},
            endSheet(p){assert.equal(p,panel);assert(attached);order.push('end');},
            beginSheetCompletionHandler(p){assert.equal(p,panel);assert(!attached);
                attached=true;order.push('attach');}};
        const ObjC={unwrap:x=>x}, $=()=>null;
        const save={tag:1,isEqual:s=>s===save}, back={tag:0,isEqual:s=>s===back};
        const panel={windowNumber:19,makeFirstResponder(b){focused=b;},
            orderOut(){attached=false;order.push('hide');}};
        function pickFile(f,s,saveRequested){
            assert(!attached);
            assert(aux.picking);
            assert.equal(f.text,'verified');
            assert(saveRequested);
            order.push('picker');
            picks++;
            chooseAux(save);
            answerAux(aux,'back');
            assert.equal(reply,null);
            return letsSave ? '/test/synthetic.md' : null;
        }
        aux={panel,attached:true,exit:'back',
            frame:{mode:'confirmSave',actions:[['back','Back'],['save','Save']],text:'verified'},
            body:{string:'verified'},controls:[back,save]};
        const sheet=aux;
        chooseAux(save);
        event={...event,type:1};
        chooseAux(save);
        event={...event,type:2,clickCount:1,windowNumber:5};
        chooseAux(save);
        event={...event,windowNumber:19};
        chooseAux({tag:1});
        event={...event,timestamp:3};
        chooseAux(save);
        event={...event,timestamp:5};
        aux.body.string='mismatch';
        chooseAux(save);
        assert.equal(picks,0);
        assert.equal(stops,0);
        assert.equal(reply,null);
        aux.body.string='verified';
        chooseAux(save);
        assert.equal(picks,1);
        assert.equal(reply,null);
        assert.equal(aux,sheet);
        assert.equal(aux.body.string,'verified');
        assert.equal(focused,back);
        assert.equal(layouts,1);
        assert.deepEqual(order,['end','hide','picker','attach']);
        letsSave=true;
        chooseAux(save);
        assert.deepEqual(reply,{action:'save',start:0,end:0,all:false,text:'/test/synthetic.md'});
        assert.equal(stops,1);
        assert.equal(aux.attached,false);
        assert.deepEqual(order,['end','hide','picker','attach','end','hide','picker']);
        chooseAux(save);
        assert.equal(picks,2);
        closeAux();
        assert.deepEqual(order,['end','hide','picker','attach','end','hide','picker']);
        """)

    def test_results_stay_beside_the_verified_document_on_the_main_window(self):
        self.run_js(functions('closeAux','waitAux') +
                    functions('showNameResults','handle') + r"""
        let aux=null, reply=null, shown=true, arranged=0, made=0, removed=0, restored=0;
        const frame={mode:'review',text:'visible masked copy'};
        const body={string:frame.text,selectedRange:{location:20,length:7}};
        const mainButton={hidden:false}, hint={hidden:false}, sidebar={hidden:true};
        const status={},toggle={},query={},searchLabel={},nextSelection={},editSelection={};
        const controls=[], reviewControls={names:mainButton}, reviewFooter={}, overflow=null;
        const reviewLegend={hidden:false}, hintScroll=hint, root={addSubview(v){assert.equal(v,view);}};
        const old={isNil:()=>false};
        const view={get removeFromSuperview(){removed++;}};
        const win={contentView:root,makeFirstResponder(v){assert.equal(v,old);}};
        const ObjC={unwrap:x=>x}, $={
            NSView:{alloc:{initWithFrame(){return view;}}},
            NSMakeRect:(...v)=>v,
        };
        const anchor={y:200};
        function documentAnchor(){return anchor;}
        function restoreDocumentAnchor(at){assert.equal(at,anchor);restored++;}
        function arrange(){arranged++;}
        function layoutNameResults(){arrange();}
        function makeCopyText(s,f,editable,selectable,editing){
            assert(!editable && selectable && !editing);
            made++;
            return {string:f.text,selectedRange:{location:0,length:0}};
        }
        function makeAuxView(f,v,b,p){
            assert.equal(v,view);
            assert.equal(b,root);
            assert.equal(p,null);
            return {frame:f,view:v,panel:p,controls:[],heading:{},hint:{},status:{},responder:old};
        }
        function waitAux(o){return o;}
        const f={mode:'nameHits',previewText:frame.text,text:'Line 1 · synthetic one\nLine 2 · synthetic two',
            actions:[['pickName','Go'],['back','Back']]};
        assert.throws(()=>showNameResults({...f,previewText:'different'}));
        const o=showNameResults(f);
        assert.equal(aux,o);
        assert.equal(mainButton.hidden,true);
        assert.equal(reviewLegend.hidden,true);
        assert.equal(nextSelection.hidden,true);
        assert.equal(editSelection.hidden,true);
        assert.equal(o.body.string,f.text);
        assert.equal(body.string,frame.text);
        assert.deepEqual(body.selectedRange,{location:20,length:7});
        assert.equal(showNameResults({...f,status:'Try the other row'}),o);
        assert.equal(o.status.stringValue,'Try the other row');
        assert.equal(made,1);
        closeAux();
        assert.equal(mainButton.hidden,false);
        assert.equal(reviewLegend.hidden,false);
        assert.equal(sidebar.hidden,true);
        assert.equal(hint.hidden,false);
        assert.equal(removed,1);
        assert.equal(restored,2);
        assert.equal(arranged,3);
        """)

    def test_result_range_uses_list_utf16_offsets_and_no_document_selection(self):
        self.run_js(functions('resultSelection','answerAux') + r"""
        const ObjC={unwrap:x=>x};
        const text='𐐀 One\nLine two';
        const item={frame:{text},body:{string:text,selectedRange:{location:7,length:8}}};
        assert.deepEqual(resultSelection(item),[7,15]);
        item.body.selectedRange={location:0,length:15};
        assert.equal(resultSelection(item),null);
        item.body.selectedRange={location:7,length:0};
        assert.equal(resultSelection(item),null);
        item.body.selectedRange={location:7,length:8};
        item.body.string='different';
        assert.equal(resultSelection(item),null);
        """)

    def test_empty_batch_selection_has_visible_help_and_stable_controls(self):
        self.run_js(functions('placeLabel','clearSelection')+
                    functions('footerLayout','isCopyPreview')+
                    functions('runAction','pickFile')+r"""
        let layingOut=false, aux=null, frame, status, hint, body, controls, controlWidths;
        const win={contentView:{bounds:{size:{width:650,height:550}}}};
        const ObjC={unwrap:value=>value};
        const $={NSMakeRect:(...box)=>box};
        const heading={stringValue:'Locations'}, scroll={};
        function labelHeight(field,width){return Math.ceil(field.stringValue.length*7/width)*16+4;}
        function canUseMain(){return true;}
        function canRunAction(){return true;}
        function answer(){throw Error('Empty selection must not act');}
        for (const ko of [true,false]) {
            globalThis.text=(a,b)=>ko?a:b;
            frame={mode:'batch',actions:[['skip','Skip'],['back','Back']]};
            controls=[{},{}]; controlWidths=[184,100];
            body={selectedRange:{location:0,length:0}};
            status={stringValue:''}; hint={stringValue:'Select rows'};
            arrange();
            const before=JSON.stringify([controls,scroll.frame]);
            runAction('skip',1);
            assert.match(status.stringValue,ko?/드래그/:/drag/);
            assert(status.frame[3]>=labelHeight(status,606));
            assert(scroll.frame[1]>status.frame[1]+status.frame[3]);
            arrange();
            assert.equal(JSON.stringify([controls,scroll.frame]),before);
        }
        """)

    def test_clipboard_and_save_keep_the_entire_caution_above_actions(self):
        self.run_js(functions('placeLabel','clearSelection')+
                    functions('layoutHint','selectionWidths')+
                    functions('footerLayout','isCopyPreview')+
                    functions('layoutSheet','focusNameError')+r"""
        let layingOut=false, aux=null, frame, status, hint, hintScroll, hintHost;
        const controls=[{},{}], controlWidths=[136,100], heading={}, scroll={};
        const win={contentView:{bounds:{size:{width:650,height:550}}}};
        const ObjC={unwrap:value=>value};
        const $={NSMakeRect:(...box)=>box};
        function labelHeight(field,width){return Math.ceil(field.stringValue.length*7/width)*16+4;}
        function auxFooter(o,w){assert.equal(w,610); return 52;}
        for (const ko of [true,false]) {
            const message=ko ? '클립보드에 복사하면 다른 기기와 동기화될 수 있습니다.' :
                'The system clipboard may sync with other devices.';
            const longHint=(ko ? '저장할 글을 확인하세요. ' : 'Review the text. ').repeat(90);
            frame={mode:'clipboard',actions:[['copyNow','Copy'],['back','Back']]};
            status={stringValue:message.repeat(5)};
            hint={stringValue:longHint};
            hintScroll={};
            hintHost={};
            heading.stringValue='Clipboard';
            arrange();
            assert.equal(status.frame[1],52);
            assert.equal(status.frame[3],labelHeight(status,606));
            assert.equal(scroll.frame[1],52+status.frame[3]+4);
            assert.equal(hintScroll.frame[3],132);
            assert(hintHost.frame[3]>hintScroll.frame[3]);
            assert.equal(hint.frame[3],hintHost.frame[3]);
            const sheet={view:{bounds:{size:{width:610,height:470}}},
                frame:{mode:'confirmSave',text:'document'},scroll:{},heading:{stringValue:'Save'},
                status:{stringValue:message.repeat(5)},hint:{stringValue:longHint},hintScroll:{},hintHost:{}};
            layoutSheet(sheet);
            assert.equal(sheet.status.frame[1],52);
            assert.equal(sheet.status.frame[3],labelHeight(sheet.status,566));
            assert.equal(sheet.scroll.frame[1],52+sheet.status.frame[3]+4);
            assert.equal(sheet.hintScroll.frame[3],132);
            assert.equal(sheet.hint.frame[3],sheet.hintHost.frame[3]);
            assert(sheet.hintHost.frame[3]>132);
            // Seven lines at the standard size must fit without scrolling.
            sheet.hint.stringValue='x'.repeat(500);
            layoutSheet(sheet);
            assert.equal(sheet.hintHost.frame[3],116);
            assert.equal(sheet.hintScroll.frame[3],116);
            assert(sheet.scroll.frame[3]>=120);
        }
        """)

    def test_any_intervening_dialog_invalidates_a_clipboard_write_approval(self):
        self.run_js(functions('isSheetMode','safeAuxExit') + functions('handle','run') + r"""
        let pendingSelection=null, approvedText='approved', frame={mode:'clipboard'}, reply;
        function showSheet(f){assert.equal(approvedText,null);return {action:'cancel'};}
        function closeAux(){}
        function copyApproved(f){assert.equal(approvedText,null);throw Error('approval');}
        handle({mode:'confirmSave',text:'approved'});
        assert.equal(frame.mode,'clipboard');
        assert.throws(()=>handle({mode:'write',text:'approved'}),/approval/);
        """)
