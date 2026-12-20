// Only an edited local file may reach the uploader. Cancel never sends the original.
function reviewShot(src) {
  return new Promise(resolve => {
    if (typeof wx.editImage !== "function") {
      wx.showModal({ title:"请先更新微信", content:"当前版本不能编辑截图。您可以取消后直接输入顾客原话。", showCancel:false });
      resolve(null);
      return;
    }
    wx.editImage({
      src,
      fail: () => resolve(null),
      success: ({tempFilePath}) => {
        if (!tempFilePath || tempFilePath === src) return resolve(null);
        wx.showModal({
          title: "确认已裁剪或遮挡",
          content: "请确认只保留顾客问题，已遮住头像、姓名、电话和地址。编辑后的图片会上传到素材库并交给配置的视觉模型处理。输入草稿不会发送。也可取消后直接输入顾客原话。",
          confirmText: "确认发送",
          success: res => resolve(res.confirm ? tempFilePath : null),
          fail: () => resolve(null),
        });
      },
    });
  });
}

module.exports = { reviewShot };
