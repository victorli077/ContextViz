"""Start a local-only SJTU session. Never persist credentials."""
import getpass,os,sys,webbrowser
from threading import Timer
import agent
import uvicorn

def main():
    print('请在校园网或交大 VPN 下使用。密钥只用于本次进程。')
    agent.KEY=getpass.getpass('SJTU API Key (hidden): ').strip()
    if not agent.KEY:sys.exit('未输入密钥')
    agent.BASE='https://models.sjtu.edu.cn/api/v1'
    agent.MODEL='deepseek-chat'
    agent.VISION='qwen'
    if (agent.ROOT/'research/macbert/model.safetensors').is_file():
        os.environ['CONTEXTVIZ_CLASSIFIER']='macbert'
        agent.classify('比较模型性能')
    print('打开工作台后，请手动勾选多模态 API。')
    agent.URL='http://127.0.0.1:8766'
    config=uvicorn.Config(agent.app,host='127.0.0.1',port=8766)
    server=uvicorn.Server(config)
    def launch():
        if server.started:webbrowser.open(agent.URL)
    Timer(2,launch).start()
    server.run()
if __name__=='__main__':main()
