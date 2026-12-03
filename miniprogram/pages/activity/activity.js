const api = require("../../lib/api");
const FILTERS = [["auto","模板默认"],["none","保留原色"],["warm_fresh","美食增鲜"],["bw_contrast","黑白高对比"]];
Page({
  data: {fields:[], themes:[], filters:FILTERS, draft:{}, reversedName:"", busy:false, result:"", error:""},
  async onLoad(options = {}) {
    try {
      const id = options.template;
      const template = id ? (await api.request("portrait-templates"))[id] : await api.request("activity-guide");
      if (!template || !Array.isArray(template.fields)) throw new Error("找不到该模板。");
      const draft = {};
      template.fields.forEach(([key]) => { draft[key] = template[key] || ""; });
      const themes = Array.isArray(template.themes) ? template.themes : [];
      if (themes.length) draft.theme = themes[0].id;
      this.endpoint = id ? "portrait-templates/"+id : "activity-guide";
      if (template.name) wx.setNavigationBarTitle({title:template.name});
      this.setData({fields:template.fields, themes, draft, portrait:!!id, cover:api.base()+"/designs/"+(id || "monthly-guide")+".webp"});
    } catch(e) {this.setData({error:e.message});}
  },
  change(key,value) {
    this.setData({["draft."+key]:value,result:"",error:""});
  },
  edit(e) { this.change(e.currentTarget.dataset.key,e.detail.value); },
  remove(e) { this.change(e.currentTarget.dataset.key,""); },
  pickTheme(e) {
    const theme = e.currentTarget.dataset.id;
    const draft = {...this.data.draft, theme};
    delete draft.tokens;
    this.setData({draft, reversedName:"", result:"", error:""});
  },
  pickFilter(e) {
    this.change("photoFilter", e.currentTarget.dataset.id);
  },
  pick(e) {
    const key = e.currentTarget.dataset.key;
    wx.chooseMedia({count:1,mediaType:["image"],success:async res=>{
      this.setData({busy:true});
      try {this.change(key,(await api.upload(res.tempFiles[0].tempFilePath)).id);}
      catch(e) {this.setData({error:e.message});} finally {this.setData({busy:false});}
    }});
  },
  reverseRef() {
    wx.chooseMedia({count:1,mediaType:["image"],success:async res=>{
      this.setData({busy:true,error:""});
      try {
        const asset = await api.upload(res.tempFiles[0].tempFilePath);
        const out = await api.request("portrait-templates/reverse","POST",{reference:asset.id, ...(this.data.draft.photo ? {photo:this.data.draft.photo} : {})});
        const path = wx.env.USER_DATA_PATH+"/activity-guide.png";
        wx.getFileSystemManager().writeFileSync(path,out.png,"base64");
        this.setData({draft:{...this.data.draft, theme:"", tokens:out.tokens}, reversedName:out.styleName, result:path});
      } catch(e) {this.setData({error:e.message});} finally {this.setData({busy:false});}
    }});
  },
  async render() {
    this.setData({busy:true,error:""});
    try {
      const {png} = await api.request(this.endpoint,"POST",this.data.draft);
      const path = wx.env.USER_DATA_PATH+"/activity-guide.png";
      wx.getFileSystemManager().writeFileSync(path,png,"base64");
      this.setData({result:path});
    } catch(e) {this.setData({error:e.message});} finally {this.setData({busy:false});}
  },
  save() {wx.saveImageToPhotosAlbum({filePath:this.data.result,success:()=>wx.showToast({title:"已保存"}),fail:()=>wx.previewImage({urls:[this.data.result]})});}
});
