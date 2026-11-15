"""Research-only keypoint CNN. Same public GITW split as ridge baseline.
A point is not a segmentation mask; no production promotion.
"""
import argparse,hashlib,json,random
from pathlib import Path
import numpy as np
from PIL import Image
import torch
from torch import nn
from torch.utils.data import DataLoader,Dataset

SIZE=96; GRID=24
def load(root,split,seen):
    folder=root/split
    files=list(folder.rglob("annotations.json"))
    if len(files)!=1:raise ValueError("Missing split annotation")
    p=files[0];doc=json.loads(p.read_text())
    cats={c["id"]:c["keypoints"] for c in doc["categories"]}
    imgs={i["id"]:i for i in doc["images"]};rows=[];used=set()
    for a in doc["annotations"]:
        ident=a["image_id"];info=imgs[ident]
        names=cats[a["category_id"]];pts=np.asarray(a["keypoints"],dtype=float).reshape(-1,3)
        x,y,v=pts[names.index("fluid_level")]
        if v<=0:continue
        if ident in used or not (0<=x<=256 and 0<=y<=256):raise ValueError("Invalid keypoint")
        used.add(ident)
        path=(p.parent/info["file_name"]).resolve()
        if not path.is_file():path=(folder/info["file_name"]).resolve()
        if not path.is_relative_to(folder.resolve()) or not path.is_file():raise ValueError("Invalid image path")
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in seen:continue
        seen.add(digest);rows.append((path,x/256,y/256))
    if len(rows)<10:raise ValueError("Too few labeled images")
    return rows
class Glass(Dataset):
    def __init__(self,rows,augment=False):
        self.rows=rows;self.augment=augment
        self.axis=torch.arange(GRID,dtype=torch.float32)
    def __len__(self):return len(self.rows)
    def __getitem__(self,i):
        p,x,y=self.rows[i]
        with Image.open(p) as img:
            if img.size!=(256,256):raise ValueError("Wrong crop size")
            arr=np.asarray(img.convert("RGB").resize((SIZE,SIZE),Image.Resampling.BILINEAR),dtype=np.float32)/255
        if self.augment and random.random()<.5:
            arr=arr[:,::-1].copy();x=1-x
        if self.augment:
            arr=np.clip(arr*random.uniform(.85,1.15),0,1)
        point=torch.tensor([x,y],dtype=torch.float32)
        xx,yy=torch.meshgrid(self.axis,self.axis,indexing="xy")
        target=torch.exp(-((xx-x*(GRID-1))**2+(yy-y*(GRID-1))**2)/(2*1.3**2))
        target=target/target.sum()
        return torch.from_numpy(arr.transpose(2,0,1).copy()),target,point
class Net(nn.Module):
    def __init__(self):
        super().__init__()
        self.net=nn.Sequential(nn.Conv2d(3,24,3,padding=1),nn.BatchNorm2d(24),nn.ReLU(),nn.MaxPool2d(2),
            nn.Conv2d(24,48,3,padding=1),nn.BatchNorm2d(48),nn.ReLU(),nn.MaxPool2d(2),
            nn.Conv2d(48,64,3,padding=1),nn.BatchNorm2d(64),nn.ReLU(),
            nn.Conv2d(64,64,3,padding=1),nn.ReLU(),nn.Conv2d(64,1,1))
    def forward(self,x):return self.net(x).flatten(1)
def decode(logits):
    prob=logits.softmax(1).reshape(-1,GRID,GRID)
    a=torch.linspace(0,1,GRID,device=logits.device)
    return torch.stack(((prob.sum(1)*a).sum(1),(prob.sum(2)*a).sum(1)),1)
@torch.no_grad()
def evaluate(model,loader):
    model.eval();errors=[]
    for x,_,point in loader:errors.append((decode(model(x))-point).numpy()*256)
    d=np.concatenate(errors)
    return {"n":len(d),"mean_pixel_distance":float(np.linalg.norm(d,axis=1).mean()),"mae_y_px":float(abs(d[:,1]).mean())}
def main():
    p=argparse.ArgumentParser();p.add_argument("root",type=Path);p.add_argument("--out",type=Path,required=True);p.add_argument("--revision",required=True);p.add_argument("--epochs",type=int,default=18);a=p.parse_args()
    if not 1<=a.epochs<=60:raise ValueError("epochs must be 1–60")
    random.seed(42);np.random.seed(42);torch.manual_seed(42);torch.set_num_threads(2)
    seen=set();test=load(a.root,"test",seen);val=load(a.root,"val",seen);train=load(a.root,"train",seen)
    tr=DataLoader(Glass(train,True),batch_size=32,shuffle=True);va=DataLoader(Glass(val),batch_size=32);te=DataLoader(Glass(test),batch_size=32)
    model=Net();optim=torch.optim.AdamW(model.parameters(),lr=.002)
    best=None;history=[]
    for epoch in range(a.epochs):
        model.train()
        for x,target,_ in tr:
            optim.zero_grad();loss=-(target.flatten(1)*model(x).log_softmax(1)).sum(1).mean();loss.backward();optim.step()
        score=evaluate(model,va);history.append(score)
        if best is None or score["mean_pixel_distance"]<best[0]:
            best=(score["mean_pixel_distance"],{k:v.detach().clone() for k,v in model.state_dict().items()},epoch+1)
        print(json.dumps({"epoch":epoch+1,"validation":score}),flush=True)
    model.load_state_dict(best[1]);a.out.mkdir(parents=True,exist_ok=True)
    # Tensor-only state_dict; no executable model object.
    torch.save(model.state_dict(),a.out/"heatmap-state.pt")
    report={"status":"research_only","production_approved":False,"dataset_revision":a.revision,"architecture":"heatmap-cnn-v1",
      "source":"https://huggingface.co/datasets/tlpss/gitw-256x256","license":"CC BY 4.0; Adriaens et al., DOI 10.5281/zenodo.17288503",
      "train_n":len(train),"validation_n":len(val),"best_epoch":best[2],"validation":history[best[2]-1],"test":evaluate(model,te),
      "weights_sha256":hashlib.sha256((a.out/"heatmap-state.pt").read_bytes()).hexdigest(),
      "note":"Drinking-glass point benchmark, not a vial detector or chemical model. Source split may share near-duplicate preparations."}
    (a.out/"report.json").write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
if __name__=="__main__":main()
