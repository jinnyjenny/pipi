# 주수별 초음파 레이아웃 웹페이지 (사진 + 10초 영상)

피클 없이 누구나 링크만 열면 사진·영상을 넣고 문구·주수를 수정해 이미지(PNG) 또는 10초 영상(MP4)으로 저장할 수 있는 웹앱입니다.

## 배포 방법 (Render 기준, 무료 플랜 가능)

1. 이 폴더의 파일(`app.py`, `index.html`, `requirements.txt`, `Dockerfile`)을 GitHub 저장소에 올립니다.
2. [Render](https://render.com)에 로그인 후 **New → Web Service**를 선택하고 해당 GitHub 저장소를 연결합니다.
3. **Language / Runtime**을 **Docker**로 선택합니다. (Dockerfile 안에 `ffmpeg`가 포함돼 있어 별도 설정이 필요 없습니다.)
4. **Create Web Service**를 누르면 몇 분 뒤 공개 URL(`https://...onrender.com`)이 생성됩니다.

> 참고: 무료 플랜은 일정 시간 접속이 없으면 서버가 잠깐 멈췄다 켜지므로, 첫 접속 시 20~30초 정도 걸릴 수 있습니다.
