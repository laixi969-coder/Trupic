const api = require("../../lib/api");
Page({
  data: {fields:[], draft:{}, busy:false, result:"", error:""},
  async onLoad() {
    try {
      const {fields,...draft} = await api.request("activity-guide");
      this.setData({fields,draft,cover:api.base()+"/designs/monthly-guide.webp"});
    } catch(e) {this.setData({error:e.message});}
  },
  change(key,value) {
    this.setData({["draft."+key]:value,result:"",error:""});
  },
  edit(e) { this.change(e.currentTarget.dataset.key,e.detail.value); },
  remove(e) { this.change(e.currentTarget.dataset.key,""); },
  pick(e) {
    const key = e.currentTarget.dataset.key;
    wx.chooseMedia({count:1,mediaType:["image"],success:async res=>{
      this.setData({busy:true});
      try {this.change(key,(await api.upload(res.tempFiles[0].tempFilePath)).id);}
      catch(e) {this.setData({error:e.message});} finally {this.setData({busy:false});}
    }});
  },
  async render() {
    this.setData({busy:true,error:""});
    try {
      const {png} = await api.request("activity-guide","POST",this.data.draft);
      const path = wx.env.USER_DATA_PATH+"/activity-guide.png";
      wx.getFileSystemManager().writeFileSync(path,png,"base64");
      this.setData({result:path});
    } catch(e) {this.setData({error:e.message});} finally {this.setData({busy:false});}
  },
  save() {wx.saveImageToPhotosAlbum({filePath:this.data.result,success:()=>wx.showToast({title:"已保存"}),fail:()=>wx.previewImage({urls:[this.data.result]})});}
});
