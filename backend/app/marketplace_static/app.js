"use strict";
const $=id=>document.getElementById(id);
let token=null, me=null, categories=[], view="home", renderVersion=0, preferredCategory="", preferredQuery="";
const ST={open:"Открыта",assigned:"Назначен мастер",submitted:"Ожидает подтверждения",done:"Выполнена",cancelled:"Отменена"};
function el(tag, attrs={}, ...children){
 const e=document.createElement(tag);
 for(const [k,v] of Object.entries(attrs)){if(k==="class")e.className=v;else if(k.startsWith("on"))e.addEventListener(k.slice(2),v);else if(v!==false&&v!=null)e.setAttribute(k,v);}
 for(const c of children.flat(Infinity))if(c!=null)e.append(c instanceof Node?c:document.createTextNode(String(c)));
 return e;
}
const btn=(text,click,primary=false)=>el("button",{type:"button",class:primary?"primary":"",onclick:()=>Promise.resolve().then(click).catch(error)},text);
const money=n=>new Intl.NumberFormat("ru-RU").format(n)+" ₽";
const error=e=>{$("notice").textContent=e.message||String(e);};
async function api(path,method="GET",body){
 const headers={};if(token)headers.Authorization="Bearer "+token;if(body!==undefined)headers["Content-Type"]="application/json";
 const r=await fetch("/api"+path,{method,headers,body:body===undefined?undefined:JSON.stringify(body)});
 const x=await r.json();if(!r.ok)throw Error(typeof x.detail==="string"?x.detail:"Проверьте введённые данные");return x;
}
function goto(v){view=v;$("notice").textContent="";return render();}
function field(title,name,type="text",extra={}){return el("label",{},title,el("input",{name,type,required:true,...extra}));}
function area(title,name,required=true){return el("label",{},title,el("textarea",{name,required,maxlength:1500}));}
function select(title,name,options,first){return el("label",{},title,el("select",{name,required:true},first?el("option",{value:""},first):null,options.map(v=>el("option",{value:v},v))));}
function form(fields,caption,send){const submit=el("button",{type:"submit",class:"primary"},caption);const f=el("form",{onsubmit:async ev=>{ev.preventDefault();submit.disabled=true;$("notice").textContent="";try{await send(Object.fromEntries(new FormData(f)));}catch(e){error(e);}finally{submit.disabled=false;}}},fields,submit);return f;}
function card(...children){return el("article",{class:"card"},children);}
function notice(s){$("notice").textContent=s;}
function identity(){return me?me.name+" · "+(me.role==="customer"?"Заказчик":"Исполнитель"):"Гость";}
function auth(reg){
 const box=$("workspace");box.replaceChildren(el("h2",{},reg?"Регистрация":"Вход"));
 const role=el("select",{name:"role"},el("option",{value:"customer"},"Заказчик"),el("option",{value:"worker"},"Исполнитель"));
 const spec=select("Специальность","specialty",categories);
 spec.hidden=true;role.addEventListener("change",()=>{spec.hidden=role.value!=="worker";});
 const fields=[field("Логин (латиница)","login","text",{maxlength:64,autocomplete:"username"}),field("Пароль","password","password",{minlength:reg?10:1,maxlength:128,autocomplete:reg?"new-password":"current-password"})];
 if(reg)fields.push(field("Отображаемое имя","name"),field("Город","city"),el("label",{},"Роль",role),spec,area("Опыт и навыки","bio",false));
 box.append(card(form(fields,reg?"Создать аккаунт":"Войти",async d=>{const x=await api(reg?"/register":"/login","POST",d);token=x.token;me=x.account;await goto("mine");notice("Вы вошли: "+identity());}),el("p",{class:"muted"},"Используйте только тестовые данные.")));
}
function filterForm(send,mode){
 const cat=select("Категория","category",["Все",...categories]);
 cat.querySelector("select").value=preferredCategory||"Все";
 const fields=[field("Город","city","text",{required:false,value:me?.city||""}),cat];
 if(mode==="workers")fields.push(field("Услуга или имя мастера","q","search",{required:false,value:preferredQuery,maxlength:120}),el("label",{},"Сортировка",el("select",{name:"sort"},el("option",{value:"rating"},"По рейтингу"),el("option",{value:"price"},"По цене"),el("option",{value:"recent"},"Новые анкеты"))));
 return form(fields,"Найти",d=>send(d.city,d.category==="Все"?"":d.category,d.q||"",d.sort||"rating"));
}
function homeScreen(box){
 box.append(el("h2",{},"Какая помощь нужна?"),el("div",{class:"category-grid"},categories.map((name,i)=>el("button",{type:"button",class:"category",onclick:()=>{preferredCategory=name;preferredQuery="";goto("workers").catch(error);}},el("span",{class:"category-icon","aria-hidden":"true"},["ϟ","◉","▤","⌂","↗","✳","⊞","✧","▧","＋"][i]||"•"),el("strong",{},name),el("span",{class:"muted"},"Найти мастера →")))),el("h2",{},"Как это работает"),el("div",{class:"grid"},card(el("span",{class:"step"},"01"),el("h3",{},"Опишите задачу"),"Укажите город, услугу и бюджет."),card(el("span",{class:"step"},"02"),el("h3",{},"Сравните отклики"),"Мастера предложат цену. Обсудите условия в личном чате."),card(el("span",{class:"step"},"03"),el("h3",{},"Выберите мастера"),"Подтвердите результат и оставьте отзыв.")));
}
function profileEditor(){
 const spec=select("Специальность","specialty",categories);spec.querySelector("select").value=me.specialty;
 const bio=area("О себе","bio",false);bio.querySelector("textarea").value=me.bio;
 const services=area("Услуги и навыки","services",false);services.querySelector("textarea").value=me.services||"";
 return card(el("h3",{},"Моя анкета"),form([field("Город","city","text",{value:me.city}),spec,bio,services,field("Стаж, лет","experience","number",{min:0,max:80,value:me.experience}),field("Стоимость услуг от, ₽ (0 — договорная)","price_from","number",{min:0,max:10000000,value:me.price_from})],"Сохранить анкету",async d=>{d.experience=Number(d.experience);d.price_from=Number(d.price_from);me=await api("/me/profile","PUT",d);await render();notice("Анкета обновлена");}));
}
function chatBox(o){
 const box=el("div",{class:"chat"}),history=el("div",{class:"chat-history"});
 async function load(){const messages=await api("/offers/"+o.id+"/messages");history.replaceChildren(...(messages.length?messages.map(m=>el("div",{class:m.author_id===me.id?"bubble own":"bubble"},el("small",{},m.author_id===me.id?"Вы":"Собеседник"),el("p",{},m.body))):[el("p",{class:"muted"},"Сообщений пока нет")]));}
 box.hidden=true;box.append(history,btn("Обновить сообщения",load),form([area("Сообщение","body")],"Отправить",async d=>{await api("/offers/"+o.id+"/messages","POST",d);box.querySelector("textarea").value="";await load();}));
 return el("div",{},btn("Обсудить в чате",async()=>{box.hidden=!box.hidden;if(!box.hidden)await load();}),box);
}
async function render(){
 const version=++renderVersion;
 $("nav").replaceChildren(btn("Главная",()=>goto("home")),btn("Заявки",()=>goto("jobs")),btn("Мастера",()=>goto("workers")),me?btn("Кабинет",()=>goto("mine")):btn("Войти",()=>goto("login")),me?btn("Выйти",async()=>{try{await api("/logout","POST");}finally{token=null;me=null;await goto("jobs");}}):btn("Регистрация",()=>goto("register"),true));
 $("hero-actions").replaceChildren(btn(me?"Мой кабинет":"Разместить заявку",()=>goto(me?"mine":"register"),true),btn("Найти мастера",()=>goto("workers")));
 const box=$("workspace");box.replaceChildren();if(view==="home"){homeScreen(box);return;}if(view==="login"||view==="register"){auth(view==="register");return;}
 if(view==="mine"){
   if(!me)return goto("login");
   box.append(el("h2",{},"Личный кабинет"),card(el("strong",{},identity()),el("p",{class:"muted"},me.city)));
   if(me.role==="worker")box.append(profileEditor());
   if(me.role==="customer")box.append(card(el("h3",{},"Новая заявка"),form([field("Что нужно сделать","title"),area("Описание без адресов и контактов","description"),field("Город","city"),select("Категория","category",categories),field("Бюджет, ₽","budget","number",{min:1,max:10000000})],"Опубликовать",async d=>{d.budget=Number(d.budget);await api("/jobs","POST",d);await render();notice("Заявка опубликована");})));
   const rows=await api("/mine");if(version!==renderVersion)return;
   box.append(el("h2",{},"Мои заявки"),el("div",{class:"grid"},rows.length?rows.map(j=>jobCard(j,true)):card("Здесь будут ваши заявки и предложения.")));return;
 }
 const list=el("div",{class:"grid"});box.append(el("h2",{},view==="workers"?"Каталог мастеров":"Открытые заявки"),card(filterForm(load,view)),list);
 const mode=view;
 async function load(city="",cat="",query="",sort="rating"){
   const q=new URLSearchParams({city,[mode==="workers"?"specialty":"category"]:cat});if(mode==="workers"){q.set("q",query);q.set("sort",sort);}
   const data=await api((mode==="workers"?"/workers":"/jobs")+"?"+q);
   if(version!==renderVersion)return;
   list.replaceChildren(...(data.length?data.map(x=>mode==="workers"?workerCard(x):jobCard(x,false)):[card("Пока ничего не найдено. Измените фильтр или создайте тестовую заявку.")]));
 }
 await load(me?.city||"",preferredCategory,preferredQuery);
}
function workerCard(w){const reviews=el("div",{});return card(el("span",{class:"tag"},w.specialty),el("h3",{},w.name),el("div",{class:"muted"},w.city),el("p",{},w.rating==null?"Пока нет оценок":"★ "+w.rating+" · "+w.review_count+" оценок"),el("div",{class:"row"},el("span",{class:"tag"},"Стаж: "+w.experience+" лет"),el("span",{class:"tag"},"Заказов выполнено: "+w.completed)),el("p",{class:"price"},w.price_from?"от "+money(w.price_from):"Цена договорная"),el("p",{},w.bio||"О себе не указано"),w.services?el("p",{},w.services):null,btn("Отзывы",async()=>{const r=await api("/profiles/"+w.id+"/reviews");reviews.replaceChildren(...(r.length?r.map(x=>el("p",{},"★ "+x.score+" — "+x.note)):[el("p",{},"Отзывов нет")]));}),reviews);}
function jobCard(j,mine){
 const c=card(el("span",{class:"tag"},j.category),el("h3",{},j.title),el("div",{class:"muted"},j.city+" · "+ST[j.status]),el("p",{},j.description),el("div",{class:"price"},money(j.agreed_price??j.budget)));
 async function action(a,body){await api("/jobs/"+j.id+"/"+a,"POST",body);await render();notice("Состояние обновлено");}
 if(j.status==="open"&&me?.role==="worker"&&!(mine&&j.offers?.length))c.append(form([field("Ваша цена, ₽","price","number",{min:1,max:10000000}),area("Условия","note",false)],"Предложить цену",async d=>{d.price=Number(d.price);await action("offer",d);}));
 if(mine){
   for(const o of j.offers||[])c.append(el("div",{class:"offer"},el("strong",{},o.worker.name+" · "+money(o.price)),el("p",{class:"muted"},o.worker.rating==null?"Без оценок":"★ "+o.worker.rating),el("p",{},o.note),chatBox(o),me.id===j.customer_id&&j.status==="open"?btn("Выбрать мастера",()=>action("accept",{offer_id:o.id}),true):null));
   if(me.id===j.worker_id&&j.status==="assigned")c.append(btn("Работа выполнена",()=>action("submit"),true));
   if(me.id===j.customer_id&&j.status==="submitted")c.append(btn("Подтвердить выполнение",()=>action("complete"),true));
   if(me.id===j.customer_id&&j.status==="open")c.append(btn("Отменить заявку",()=>{if(confirm("Отменить заявку?"))return action("cancel");}));
   if(j.status==="done"&&!j.reviewed)c.append(form([field("Оценка от 1 до 5","score","number",{min:1,max:5}),area("Отзыв","note",false)],"Оставить отзыв",async d=>{d.score=Number(d.score);await action("review",d);}));
 }
 return c;
}
(async()=>{categories=await api("/categories");await render();})().catch(error);
$("quick-search").addEventListener("submit",e=>{e.preventDefault();preferredQuery=$("quick-query").value.trim();preferredCategory="";goto("workers").catch(error);});
