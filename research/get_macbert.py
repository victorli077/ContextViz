import requests, hashlib, pathlib, concurrent.futures, time
d=pathlib.Path(__file__).parent/'pretrained'
d.mkdir(exist_ok=True)
base='https://www.modelscope.cn/api/v1/models/hfl/chinese-macbert-base/repo/'
for n in range(6):
 try:
  files=requests.get(base+'files',timeout=30).json()['Data']['Files']
  break
 except Exception as e:print(str(e)[:90]);time.sleep(2)
print([(f['Name'],f['Size'],f.get('Sha256')) for f in files])
def download(f):
 name=f['Name']
 if name not in ['config.json','vocab.txt','pytorch_model.bin']:return
 path=d/name
 if path.exists() and hashlib.file_digest(path.open('rb'),'sha256').hexdigest()==f['Sha256']:return
 for url in [base+'?Revision=master&FilePath='+name,'https://huggingface.co/hfl/chinese-macbert-base/resolve/main/'+name,'https://modelscope.cn/models/hfl/chinese-macbert-base/resolve/master/'+name]*2:
  try:
   r=requests.get(url,stream=True,timeout=60)
   print(name,r.status_code,r.headers.get('content-length'))
   r.raise_for_status()
   with path.open('wb') as out:
    for chunk in r.iter_content(1024*1024):out.write(chunk)
   if hashlib.file_digest(path.open('rb'),'sha256').hexdigest()==f['Sha256']:
    print(name,'verified')
    return
  except Exception as e:print(str(e)[:100])
 raise ValueError(name)
list(concurrent.futures.ThreadPoolExecutor(3).map(download,files))
