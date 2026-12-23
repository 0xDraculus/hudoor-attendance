"use strict";
(()=>{
 const $=(sel,root=document)=>root.querySelector(sel), all=(sel,root=document)=>Array.from(root.querySelectorAll(sel));
 const demo=window.hudoorPreview;
 let toastTimer,serial=0,invalidCounter=0;
 function toast(text){
   const node=$(".toast"); node.textContent=text; node.hidden=false;
   clearTimeout(toastTimer); toastTimer=setTimeout(()=>node.hidden=true,5000);
 }
 function clear(el){
   if(el.dataset.err){document.getElementById(el.dataset.err)?.remove();el.removeAttribute("aria-describedby");delete el.dataset.err}
   el.removeAttribute("aria-invalid");
 }
 function fail(el,text){
   clear(el);
   const hint=document.createElement("span");
   hint.className="field-error";hint.id="invalid-"+(++invalidCounter);hint.setAttribute("role","alert");hint.textContent=text;
   (el.closest(".control")||el).after(hint);
   el.dataset.err=hint.id;el.setAttribute("aria-describedby",hint.id);el.setAttribute("aria-invalid","true");el.focus();return false;
 }
 function validate(form){
   for (const el of form.querySelectorAll("input,select")){
     clear(el);
     if(!el.validity.valid || (el.required && !el.value.trim()))return fail(el,el.validity.valueMissing?"هذا الحقل مطلوب.":"تحقّق من القيمة أو النطاق المسموح.");
   }
   const a=form.elements.namedItem("start"),b=form.elements.namedItem("end");
   if(a && b && a.value && b.value){
     if(a.type==="time"){
       const minutes=(b.valueAsNumber-a.valueAsNumber)/60000;
       if(minutes<=0)return fail(b,"يجب أن تنتهي الوردية في اليوم نفسه بعد وقت بدايتها.");
       const grace=form.elements.namedItem("grace");
       if(grace && Number(grace.value)>=minutes)return fail(grace,"اجعل فترة السماح أقصر من الوردية.");
     }
     if(a.value>b.value)return fail(b,"اختر نهاية بعد البداية أو في التاريخ نفسه.");
     if(form.id==="filters" && (b.valueAsNumber-a.valueAsNumber)/86400000>365)return fail(b,"اختر فترة لا تتجاوز 366 يوماً.");
   }
   if(form.id==="filters"){
     const input=$("#lookup"),key=input.value.trim().toLowerCase();
     const possible=all("#staff option").filter(opt=>opt.value.toLowerCase().includes(key));
     const exact=possible.find(opt=>[opt.dataset.code,opt.value].includes(input.value.trim()));
     const found=exact || (possible.length===1 && (!/^\d+$/.test(key) || possible[0].dataset.code===key) && possible[0]);
     if(key && !found)form.querySelector("dialog[open]")?.close();
     if(key && !found)return fail(input,possible.length?"اختر اسماً من القائمة أو اكتب الرقم كاملاً.":"لم نجد الموظف. تحقّق من الاسم أو الرقم.");
     form.elements.employee.value=key?found.dataset.code:"";
   }
   return true;
 }
 function wire(){
   const filters=$("#filters"), nav=$("#nav"), hamburger=$("#hamburger"), theme=$("[data-theme-toggle]");
   const updateTheme=()=>theme?.setAttribute("aria-pressed",String(document.documentElement.dataset.theme==="dark"));
   updateTheme();
   theme?.addEventListener("click",()=>{
     const root=document.documentElement;root.dataset.theme=root.dataset.theme==="dark"?"light":"dark";
     try{localStorage.setItem("hudoor-appearance",root.dataset.theme)}catch{}
     updateTheme();
   });
   hamburger?.addEventListener("click",()=>hamburger.setAttribute("aria-expanded",String(nav.classList.toggle("open"))));
   nav?.addEventListener("focusout",e=>{
     if(nav.classList.contains("open") && !nav.contains(e.relatedTarget) && e.relatedTarget!==hamburger){
       nav.classList.remove("open");hamburger.setAttribute("aria-expanded","false");
     }
   });
   $("#reveal")?.addEventListener("click",e=>{
     const input=$("#pass"), button=e.currentTarget;input.type=input.type==="text"?"password":"text";
     button.setAttribute("aria-pressed",String(input.type==="text"));
     $("use",button).setAttribute("href",input.type==="text"?"#i-eye-off":"#i-eye");
   });
   all("dialog").forEach(dialog=>{
     dialog.addEventListener("close",()=>{
       if(dialog.id==="drawer")serial++;
       all("input,select",dialog).forEach(el=>{
         clear(el);
         if(dialog.closest("#filters") && "previous" in el.dataset)el.value=el.dataset.previous;
       });
     });
   });
   const staff=$("#staff-search");
   staff?.addEventListener("input",()=>{
     const term=staff.value.trim().toLowerCase(),staffRows=all("[data-staff]");
     staffRows.forEach(row=>row.hidden=!row.dataset.staff.toLowerCase().includes(term));
     $("#no-staff").hidden=!term || staffRows.some(r=>!r.hidden);
   });
   $("[data-clear-staff]")?.addEventListener("click",()=>{staff.value="";staff.dispatchEvent(new Event("input"));staff.focus()});
   if(filters){
     const lookup=$("#lookup");
     filters.addEventListener("change",e=>{
       if(e.target.matches(".toolbar select"))filters.requestSubmit();
     });
     lookup.addEventListener("input",()=>{
       if(!lookup.value && filters.elements.employee.value)filters.requestSubmit();
       else if(all("#staff option").some(o=>o.value===lookup.value))filters.requestSubmit();
     });
     all("[data-days]").forEach(button=>button.addEventListener("click",()=>{
       const today=$(".hero time").dateTime, dt=new Date(today+"T00:00:00Z");
       dt.setUTCDate(dt.getUTCDate()-Number(button.dataset.days)+1);
       filters.elements.start.value=dt.toISOString().slice(0,10);filters.elements.end.value=today;
       filters.requestSubmit();
     }));
   }
   all("form").forEach(form=>{
     form.noValidate=true;
     form.addEventListener("input",e=>clear(e.target));
     form.addEventListener("submit",e=>{
       if(form.dataset.confirm && !confirm(form.dataset.confirm)){e.preventDefault();return}
       if(!validate(form)){e.preventDefault();return}
       if(demo){e.preventDefault();demo.submit(form,e.submitter,toast);return}
       if(form.method==="post"){
         if(form.ariaBusy==="true"){e.preventDefault();return}
         form.setAttribute("aria-busy","true");
         if(e.submitter){
           const b=e.submitter;b.style.inlineSize=b.offsetWidth+"px";
           b.setAttribute("aria-busy","true");b.setAttribute("aria-disabled","true");
         }
       }
     });
   });
   if($("[data-refresh]") && !demo)setTimeout(()=>location.reload(),4000);
 }
 async function showRaw(link){
   const area=$("#raw-content"),dialog=$("#drawer"),ticket=++serial;
   if(!dialog.open)dialog.showModal();
   area.setAttribute("aria-busy","true");area.innerHTML='<p class="waiting">جارٍ تحميل البصمات…</p>';
   try{
     let content;
     if(demo)content=await demo.raw(link);
     else{
       const response=await fetch(link.href,{credentials:"same-origin"});
       if(response.redirected)return location.assign("/login");
       if(!response.ok)throw Error("read failed");
       content=await response.text();
     }
     if(ticket===serial)area.innerHTML=content;
   }catch{
     if(ticket===serial){
       area.innerHTML='<p role="alert">تعذّر تحميل البصمات.</p><button type="button">إعادة المحاولة</button>';
       $("button",area).onclick=()=>showRaw(link);
     }
   }finally{if(ticket===serial)area.removeAttribute("aria-busy")}
 }
 document.addEventListener("click",event=>{
   const node=event.target,menu=$("#nav");
   if(menu?.classList.contains("open") && !node.closest("#hamburger")){
     menu.classList.remove("open");$("#hamburger").setAttribute("aria-expanded","false");
   }
   const opener=node.closest("[data-dialog]");
   if(opener){
     const dialog=document.getElementById(opener.dataset.dialog);
     all("input,select",dialog).forEach(el=>el.dataset.previous=el.value);
     dialog.showModal();return;
   }
   if(node.closest("[data-close]")){node.closest("dialog").close();return}
   const link=node.closest("a"); if(!link)return;
   if(link.hasAttribute("data-raw")){event.preventDefault();showRaw(link);return}
   if(demo && !link.hasAttribute('download') && !link.getAttribute("href").startsWith("#")){event.preventDefault();demo.navigate(link,toast)}
 });
 document.addEventListener("keydown",e=>{
   if(e.key==="Escape" && $("#nav")?.classList.contains("open")){
     $("#hamburger").click();$("#hamburger").focus();
   }
 });
 window.addEventListener("pageshow",ev=>{if(ev.persisted)all("form [aria-busy],form[aria-busy]").forEach(el=>{el.removeAttribute("aria-busy");el.removeAttribute("aria-disabled");el.style.inlineSize=""})});
 if(demo)demo.start(wire);else wire();
})();
