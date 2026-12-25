const api = require("../../lib/api");
const labels = {poster:"海报",video:"视频",copy:"文案"};

Page({
  data: {
    archive:null, works:[], total:0, query:"", visibleGroups:[], scope:"recent",
    kindFilter:"all",
    kindTabs:[{id:"all",label:"全部"},{id:"poster",label:"海报"},{id:"video",label:"视频"},{id:"copy",label:"文案"}],
    error:"", busy:false,
  },
  openChat(e) {
    wx.navigateTo({url:"/pages/agent/agent?conversation="+encodeURIComponent(e.currentTarget.dataset.id)});
  },
  onShow() {
    return this.load();
  },
  onHide() {
    this.serial = (this.serial || 0) + 1;
  },
  async load(more=false) {
    const id = this.serial = (this.serial || 0) + 1;
    const offset = more ? this.data.works.length : 0;
    this.setData({error:"", busy:true, ...(!more ? {archive:null, works:[], visibleGroups:[], filtered:[], editing:null} : {})});
    try {
      const [state, archive] = await Promise.all([
        api.request("state?collections=1&assetsLimit=1&worksLimit=40&worksOffset="+offset),
        api.request("agent/promotions"),
      ]);
      if (id !== this.serial) return;
      if (state.workspace !== archive.workspace || more && this.data.archive?.workspace !== archive.workspace)
        throw new Error("店铺已切换，请重新加载。");
      const works = state.works.map(w=>({id:w.id,kind:w.kind,title:w.title,brief:w.brief||"",label:labels[w.kind],version:w.current}));
      this.setData({archive, total:state.worksTotal, works:more ? this.data.works.concat(works) : works});
      this.filter();
    } catch(e) {
      if (id === this.serial) this.setData({error:e.message});
    } finally {
      if (id === this.serial) this.setData({busy:false});
    }
  },
  refresh(){return this.load();},
  more(){return this.load(true);},
  inspiration(){wx.navigateTo({url:"/pages/inspiration/inspiration"});},
  scope(e){this.setData({scope:e.currentTarget.dataset.scope, editing:null});},
  pickKind(e){this.setData({kindFilter:e.currentTarget.dataset.kind || "all"}); this.filter();},
  reuseWork(e){
    const w = e.currentTarget.dataset.work;
    if (!w) return;
    getApp().globalData.agentEntry = {
      workspace: this.data.archive?.workspace,
      text: "照上次「" + (w.title || "这个活动") + "」再来一次，帮我改日期和价格重出：" + (w.brief || ""),
    };
    wx.navigateTo({ url: "/pages/agent/agent?mode=new" });
  },
  filter(e){
    const query = e ? e.detail.value : this.data.query;
    const q = query.trim().toLowerCase();
    const kf = this.data.kindFilter || "all";
    const matches = s=>s.toLowerCase().includes(q);
    this.setData({query, visibleGroups:(this.data.archive?.groups || []).filter(group=>
      matches(group.title) || group.items.some(f=>matches([f.kind, f.title, f.review?.outcome].join(" ")))),
      filtered:this.data.works.filter(w=>(kf==="all" || w.kind===kf) && matches(w.label+" "+w.title))});
  },
  open(e){wx.navigateTo({url:"/pages/result/result?id="+encodeURIComponent(e.currentTarget.dataset.id)});},
  async preview(e){
    const item = e.currentTarget.dataset.file;
    const id = this.serial;
    try {
      if (item.pdf) {
        const filePath = await api.download(item.pdf);
        if(id === this.serial) wx.openDocument({filePath,fileType:"pdf",showMenu:true});
      } else {
        const urls = await Promise.all(item.images.map(path=>api.download(path)));
        if(id === this.serial) wx.previewImage({urls,current:urls[0]});
      }
    } catch(err){if(id === this.serial) this.setData({error:err.message});}
  },
  edit(e){
    const item=e.currentTarget.dataset.file;
    const [date,time]=(item.review?.due || this.data.archive.suggestedDue).split("T");
    this.setData({editing:this.data.editing===item.source ? null : item.source,
      revision:item.review?.revision || 0, outcome:item.review?.outcome || "", date, time, error:""});
  },
  outcome(e){this.setData({outcome:e.detail.value});},
  date(e){this.setData({date:e.detail.value});},
  time(e){this.setData({time:e.detail.value});},
  async save(e){
    const {editing,revision,archive,outcome,date,time,busy}=this.data;
    if (!editing || busy) return;
    const later=!!e.currentTarget.dataset.later;
    if (later ? outcome.trim() : !outcome.trim()) return;
    const id=this.serial;
    this.setData({busy:true,error:""});
    try {
      const next=await api.request("agent/promotions","POST",{workspace:archive.workspace,
        source:editing, revision, due:date+"T"+time, outcome:outcome.trim()});
      if(id!==this.serial)return;
      this.setData({archive:next,editing:null});
      this.filter();
      wx.showToast({title:later?"已加入经营待办":"已保存实际结果",icon:"none"});
    } catch(err){if(id===this.serial)this.setData({error:err.message});}
    finally {if(id===this.serial)this.setData({busy:false});}
  },
});
