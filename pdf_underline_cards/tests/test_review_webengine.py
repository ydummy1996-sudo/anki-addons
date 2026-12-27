"""Generate an end-to-end DOM/CSS test page for a real QtWebEngine renderer.
Run with Python, then load the generated HTML using QtWebEngine; title must be PUC_PASS.
"""
import json, re, sys
from pathlib import Path
from test_core import core
marks=[core.make_mark([.1,.05+.085*n,.65,.047],tape) for n,tape in enumerate(t for t in core.TAPES if t!="white")]
v=core.card_values("test.png",marks,"","","PDF",True)
v["Image"]='<img style="width:100%;height:auto" src="data:image/svg+xml,%3Csvg%20xmlns=%22http://www.w3.org/2000/svg%22%20width=%22800%22%20height=%22600%22%3E%3Crect%20width=%22800%22%20height=%22600%22%20fill=%22black%22/%3E%3C/svg%3E">'
def html(side,values):
    h=core.template(side)
    h=re.sub(r'\{\{#(\w+)\}\}(.*?)\{\{/\1\}\}',lambda m:m[2] if values[m[1]] else "",h,flags=re.S)
    return re.sub(r'\{\{(\w+)\}\}',lambda m:values[m[1]],h)
context=dict(v)
context["Marks"]=core.mark_html([core.context_mark(m) for m in marks[:2]]+marks[2:])
white=dict(v)
white["Marks"]=core.ink_html([core.make_stroke([[.1,.1],[.7,.2]],"red",.004)],None,800,600)+core.mark_html([core.context_mark(core.make_mark([.1,.05,.65,.047],"white")),core.make_mark([.1,.15,.65,.047],"white"),marks[0]])
whiteOnly=dict(v)
whiteOnly["Marks"]=core.mark_html([core.make_mark([.1,.15,.65,.047],"white")])
legacy=dict(v)
legacy["Marks"]=re.sub(r' data-puc-(?:tape|role)="[^"]+"','',v["Marks"])
from pdf_underline_cards.excerpt_core import region_html, origin_html
excerpt=dict(v)
excerpt["Marks"]=core.mark_html([core.make_mark([.1,.1,.3,.1],"white"),core.make_mark([.1,.3,.5,.1],"yellow")])+region_html([0,0,.5,.35],102,1)
child=dict(v)
child["Marks"]=core.mark_html([core.make_mark([.1,.1,.3,.1],"white")])+origin_html(101,[0,0,.5,.35])
allExtracted=dict(child)
allExtracted["Marks"]+=region_html([0,0,.5,.5],103,1)
# Prevent nested literal script close markers when embedding templates in the test script.
def js(s):return json.dumps(s,ensure_ascii=False).replace("</","<\\/")
h='<meta charset="utf-8"><style>'+core.CSS+'</style><body class="card">'+html("front",v)
h+='<script>var front='+js(html("front",v))+';var back='+js(html("back",v))+';var contextFront='+js(html("front",context))+';var contextBack='+js(html("back",context))+';var legacy='+js(html("front",legacy))+';var whiteFront='+js(html("front",white))+';var whiteBack='+js(html("back",white))+';var whiteOnly='+js(html("front",whiteOnly))+';</script>'
h+='<script>var excerptFront='+js(html("front",excerpt))+';var excerptBack='+js(html("back",excerpt))+';var childFront='+js(html("front",child))+';var allExtractedFront='+js(html("front",allExtracted))+';</script>'
h+=r"""
<script>
window.addEventListener("load",function(){
function check(ok,label){if(!ok)throw new Error(label);}
function masks(){return Array.from(document.querySelectorAll(".puc-mark"));}
function remain(){return document.querySelectorAll(".puc-mark:not(.puc-revealed)").length;}
function dispatch(key,shift,code){var e=new KeyboardEvent("keydown",{key:key,code:code||"",shiftKey:!!shift,bubbles:true,cancelable:true});return document.dispatchEvent(e);}
function switchPage(h){
    document.body.innerHTML=h;
    Array.from(document.body.querySelectorAll("script")).forEach(function(old){
        var s=document.createElement("script");s.textContent=old.textContent;old.replaceWith(s);
    });
}
try {
    check(remain()===10,"ten masks initial");
    check(window.__pucReviewShortcut("j") && remain()===9,"native J route");
    check(window.__pucReviewShortcut("l") && remain()===10,"native L route");
    check(!dispatch("ㅓ",true,"KeyJ") && remain()===9,"Korean layout physical key");
    check(window.__pucReviewShortcut("h") && remain()===10,"native H route");
    var inp=document.createElement("input");document.body.append(inp);inp.focus();
    check(!window.__pucReviewShortcut("k") && remain()===10,"native route respects text input");
    inp.remove();
    var aim=document.createElement("div");aim.id="anki-image-mediator-popup";document.body.append(aim);
    check(!window.__pucReviewShortcut("k") && remain()===10,"native route respects image mediator");
    aim.remove();
    check(window.__pucReviewShortcut("k") && remain()===0,"native K route");
    check(window.__pucReviewShortcut("h") && remain()===10,"native H reset");
    masks().forEach(function(m,i){
        var st=getComputedStyle(m);
        check(st.pointerEvents==="auto","clickable "+i);
        check(st.backgroundColor.startsWith("rgb("),"opaque background "+i);
        if(i>=8)check(st.backgroundImage!=="none","pattern exists "+i);
    });
    masks()[2].click();
    check(remain()===9 && masks()[2].classList.contains("puc-revealed"),"click one only");
    check(masks()[2].style.opacity!=="0" && getComputedStyle(masks()[2]).backgroundColor==="rgba(0, 0, 0, 0)","revealed transparent");
    check(getComputedStyle(masks()[2]).pointerEvents==="auto","opened mask remains clickable");
    masks()[2].scrollIntoView({block:"center"});
    var r=masks()[2].getBoundingClientRect();
    if(innerWidth>0&&innerHeight>0){var hit=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);check(hit===masks()[2],"real hit test on transparent mask");}
    masks()[2].click();check(remain()===10,"click again re-hides");
    masks()[2].click();check(remain()===9,"click third time reveals");
    dispatch("J",true);
    check(remain()===8 && masks()[0].classList.contains("puc-revealed"),"Shift+J first unopened");
    document.querySelector('[data-puc-action="next"]').click();
    check(remain()===7 && masks()[1].classList.contains("puc-revealed"),"next button");
    masks()[8].click();
    check(remain()===6 && getComputedStyle(masks()[8]).backgroundImage==="none","pattern removed");
    dispatch("L",true);
    check(remain()===7 && getComputedStyle(masks()[8]).backgroundImage!=="none","last opened restored pattern");
    masks()[8].click();check(remain()===6,"pattern opens again");
    dispatch("K",true);
    check(remain()===0,"Shift+K all");
    check(document.querySelector(".puc-progress").textContent==="10 / 10","progress");
    check(document.querySelector('[data-puc-action="all"]').disabled,"button disabled at end");
    check(dispatch(" ",false),"leave answer shortcut");
    dispatch("H",true);check(remain()===10,"Shift+H re-cover all");
    check(document.querySelector('[data-puc-action="hide"]').disabled,"hide disabled when all closed");
    document.querySelector('[data-puc-action="all"]').click();check(remain()===0,"open all again");
    document.querySelector('[data-puc-action="last"]').click();check(remain()===1,"last button");
    document.querySelector('[data-puc-action="hide"]').click();check(remain()===10,"all hide button");
    switchPage(front);
    check(remain()===10,"reset");
    dispatch("J",true);check(remain()===9,"one listener after reuse");
    document.querySelector('[data-puc-action="all"]').click();
    check(remain()===0,"all button");
    switchPage(back);
    check(document.querySelector(".puc-controls")!==null,"back supports re-cover controls");
    check(masks().every(function(m){return getComputedStyle(m).backgroundColor==="rgba(0, 0, 0, 0)" && getComputedStyle(m).backgroundImage==="none";}),"back all transparent");
    masks()[8].click();
    check(remain()===1 && getComputedStyle(masks()[8]).backgroundImage!=="none","back opened target can re-hide");
    masks()[8].click();check(remain()===0,"back target can reveal again");
    dispatch("H",true);check(remain()===10,"back re-hide all");
    dispatch("K",true);check(remain()===0,"back reveal all again");
    switchPage(contextFront);
    check(remain()===10,"context front all hidden");
    check(getComputedStyle(masks()[0]).borderTopStyle==="dashed","saved dashed");
    check(getComputedStyle(masks()[2]).borderTopStyle==="solid","target solid");
    dispatch("J",true);
    check(masks()[2].classList.contains("puc-revealed") && !masks()[0].classList.contains("puc-revealed"),"new target first");
    switchPage(contextBack);
    check(masks().slice(0,2).every(function(m){return getComputedStyle(m).backgroundColor.startsWith("rgb(");}),"prior context stays opaque on back");
    check(masks().slice(2).every(function(m){return getComputedStyle(m).backgroundColor==="rgba(0, 0, 0, 0)";}),"new answer exposed on back");
    check(document.querySelector(".puc-progress").textContent==="8 / 10","back progress includes initially revealed targets");
    masks()[1].click();
    check(getComputedStyle(masks()[1]).backgroundColor==="rgba(0, 0, 0, 0)" && !masks()[0].classList.contains("puc-revealed"),"back click one");
    masks()[1].click();check(!masks()[1].classList.contains("puc-revealed"),"context toggles back closed");
    dispatch("K",true);
    check(masks().every(function(m){return getComputedStyle(m).backgroundColor==="rgba(0, 0, 0, 0)";}),"back all");
    dispatch("H",true);check(remain()===10,"context and target all re-hide");
    switchPage(contextBack);check(remain()===2,"side reset default states");
    var mediator=document.createElement("div");mediator.id="anki-image-mediator-popup";document.body.append(mediator);
    check(dispatch("H",true)&&remain()===2,"do not steal mediator popup keys");
    mediator.remove();
    switchPage(legacy);
    check(remain()===10,"legacy");
    masks()[4].click();check(remain()===9,"legacy click");
    dispatch("K",true);check(remain()===0,"legacy all");
    function whiteMasks(){return Array.from(document.querySelectorAll('[data-puc-tape="white"]'));}
    function checkWhite(){
      var whites=whiteMasks();
      check(whites.length>0,"white found");
      whites.forEach(function(m){
        var st=getComputedStyle(m), opened=m.classList.contains("puc-revealed");
        check(st.backgroundColor===(opened?"rgba(0, 0, 0, 0)":"rgb(255, 255, 255)"),"white opacity follows revealed state");
        check(st.borderTopWidth==="0px" && st.borderBottomWidth==="0px" && st.outlineStyle==="none","white no outlines in either state");
        check(st.pointerEvents==="auto" && m.hasAttribute("tabindex"),"white interactive");
      });
    }
    switchPage(whiteFront);checkWhite();
    check(document.querySelector(".puc-progress").textContent==="0 / 3","white included in count");
    var ink=document.querySelector("svg.puc-ink");
    check(ink && ink.querySelector("path") && getComputedStyle(ink).pointerEvents==="none","ink overlay is noninteractive");
    check(Number(getComputedStyle(ink).zIndex)<Number(getComputedStyle(whiteMasks()[0]).zIndex),"white above ink");
    // Actual CSS hit testing on a white-only target, opened and closed.
    var target=whiteMasks()[1];
    target.scrollIntoView({block:"center"});
    var r=target.getBoundingClientRect();
    if(innerWidth>0&&innerHeight>0)check(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)===target,"white closed hit test");
    target.click();checkWhite();check(target.classList.contains("puc-revealed"),"click reveals white");
    r=target.getBoundingClientRect();
    if(innerWidth>0&&innerHeight>0)check(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)===target,"white revealed hit test");
    target.click();checkWhite();check(!target.classList.contains("puc-revealed"),"click re-hides white");
    dispatch("J",true);checkWhite();check(target.classList.contains("puc-revealed"),"white included in next reveal");
    dispatch("L",true);checkWhite();check(!target.classList.contains("puc-revealed"),"white included in undo reveal");
    dispatch("K",true);checkWhite();check(remain()===0,"all colors reveal");
    dispatch("H",true);checkWhite();check(remain()===3,"all colors re-hide");
    switchPage(whiteBack);checkWhite();
    check(!whiteMasks()[0].classList.contains("puc-revealed") && whiteMasks()[1].classList.contains("puc-revealed"),"answer reveals new white targets, context stays covered");
    whiteMasks()[0].click();checkWhite();check(remain()===0,"back context white reveals by click");
    dispatch("H",true);checkWhite();check(remain()===3,"back re-hide all");
    dispatch("K",true);checkWhite();check(remain()===0,"back reveal all");
    switchPage(whiteOnly);checkWhite();
    check(document.querySelector(".puc-controls")!==null,"white-only card retains quiz controls");
    dispatch("J",true);checkWhite();check(remain()===0,"white-only card reveals");
    dispatch("H",true);checkWhite();check(remain()===1,"white-only card re-hides");
    whiteMasks()[0].click();checkWhite();check(remain()===0,"white-only card click");
    window.pycmd=function(message){window.lastCommand=message;};
    switchPage(excerptFront);
    check(document.querySelectorAll(".puc-excerpt-delegated").length===1,"fully extracted mask delegated");
    check(document.querySelector(".puc-progress").textContent==="0 / 1","partial mask remains quiz target");
    check(getComputedStyle(masks()[0]).visibility==="hidden","delegated mask invisible even white");
    var region=document.querySelector(".puc-extracted");
    check(region.textContent==="발췌 1 완료","persistent excerpt index");
    region.click();check(region.classList.contains("puc-extract-open"),"click opens excerpt region");
    region.querySelector(".puc-extract-label").click();check(!region.classList.contains("puc-extract-open"),"label recloses excerpt region");
    document.querySelector("[data-puc-excerpt-toggle]").click();check(region.classList.contains("puc-extract-open"),"toggle all excerpts");
    check(window.__pucReviewShortcut("j")&&document.querySelector(".puc-progress").textContent==="1 / 1","only unextracted item revealed");
    check(window.__pucReviewShortcut("x")&&window.lastCommand==="puc:excerpt","native excerpt shortcut");
    window.lastCommand="";document.querySelector("[data-puc-excerpt-open]").click();check(window.lastCommand==="puc:excerpt","excerpt button");
    switchPage(excerptBack);
    check(document.querySelector(".puc-progress").textContent==="1 / 1" && !document.querySelector(".puc-extracted").classList.contains("puc-extract-open"),"answer retains excerpt exclusion");
    switchPage(childFront);
    check(document.querySelector(".puc-excerpt-status").textContent.includes("원본 노트 101"),"child provenance");
    check(document.querySelector(".puc-progress").textContent==="0 / 1","child normal quiz");
    switchPage(allExtractedFront);
    check(document.querySelector(".puc-progress").textContent==="0 / 0","all masks delegated");
    check(document.querySelector("[data-puc-action=next]").disabled,"all delegated buttons disabled");
    check(window.__pucReviewShortcut("x"),"all delegated still opens reader");
    switchPage(front);
    document.body.innerHTML="<p>Other note</p>";
    check(dispatch("J",true),"don't intercept other cards");
    document.title="PUC_PASS";
} catch(e) {document.title="PUC_FAIL "+e.message;}
});
</script>
"""
Path(sys.argv[1] if len(sys.argv)>1 else "review_test.html").write_text(h,encoding="utf-8")
