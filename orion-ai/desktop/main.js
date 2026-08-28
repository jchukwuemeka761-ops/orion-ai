const {app,BrowserWindow,shell}=require('electron');const path=require('path');
function create(){const w=new BrowserWindow({width:1500,height:950,minWidth:1000,minHeight:700,backgroundColor:'#07101f',webPreferences:{contextIsolation:true}});w.loadURL(process.env.ORION_WEB_URL||'http://localhost:5173');}
app.whenReady().then(()=>{create();app.on('activate',()=>{if(BrowserWindow.getAllWindows().length===0)create()})});app.on('window-all-closed',()=>{if(process.platform!=='darwin')app.quit()});
