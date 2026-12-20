import asyncio
import threading
import time
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import libcamera
import uvicorn
from carController import RobotCar
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from joystickController import JoystickReader
from libcamera import controls
from picamera2 import Picamera2
from picamera2.encoders import JpegEncoder
from picamera2.outputs import FileOutput
from streamOutput import StreamingOutput

SOURCE_DIR = Path(__file__).parent

# Levé quand le serveur s'arrête
stopping = threading.Event()

# Une commande de la manette déjà en cours se termine avant l'arrêt final, jamais après
drive_lock = threading.Lock()


def halt() -> None:
    """Immobilise le robot pour de bon : la manette ne peut plus relancer les moteurs."""
    with drive_lock:
        stopping.set()
        robot.stop()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
    """Démarre la caméra avec le serveur. À l'arrêt, immobilise le robot et la libère."""
    stopping.clear()
    camera_manager.setup_camera()
    yield
    try:
        halt()
    finally:
        camera_manager.cleanup()


# Initialisation de FastAPI
app = FastAPI(lifespan=lifespan)

app.mount("/static", StaticFiles(directory=SOURCE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=SOURCE_DIR / "templates")

##
# Our robot instance.
# If the iC2 from the Adafruit board is not ready, the server will still start
#   but the robot won't move.
# Basically, just the camera will work.
##
# The Crickit library resets the board when it is imported: a robot left moving by a crash
#   stops when the server starts again.
robot = RobotCar()
if robot._dummy:
    print("Adafruit MotorHat not found. Running in dummy mode.")


##
# Create a joystick instance, configure it
# Define how it's going to work (you can modify it as you please,
#   ex: a button for speed change, etc.)
# And start monitoring it in a sepearet thread.
##
joystick = JoystickReader("/dev/input/js0")
joystick_speed = 0.0
joystick_steering = 0.0
joystick_connected = False
joystick_active = True  # Deactivate joystick control if you don't want it


# Déplacer la configuration de la caméra dans une classe
class CameraManager:
    def __init__(self) -> None:
        self.picam2 = None
        self.output = StreamingOutput()
        self.jpeg_encoder = None

    def setup_camera(self) -> None:
        if self.picam2 is not None:
            return

        self.picam2 = Picamera2()
        config = self.picam2.create_video_configuration(
            main={"size": (640, 360), "format": "RGB888"},  # JpegEncoder refuse YUV420
            # Le capteur entier, à 56 i/s au plus. Son mode plus rapide rogne le champ de vision.
            sensor={"output_size": (2304, 1296), "bit_depth": 10},
            buffer_count=4,
            controls={
                "FrameDurationLimits": (20000, 20000),  # en microsecondes : 50 i/s
                # Mise au point fixe, en dioptries (1 / 0,8 = 1,25 m) : net d'environ 60 cm à
                # l'infini, sans les flous d'un autofocus qui cherche pendant que le robot roule.
                "AfMode": controls.AfModeEnum.Manual,
                "LensPosition": 0.8,
                # Moins de flou de bougé, contre plus de bruit quand la lumière baisse
                "AeExposureMode": controls.AeExposureModeEnum.Short,
                "NoiseReductionMode": controls.draft.NoiseReductionModeEnum.Minimal,
                "Brightness": 0.0,
                "Contrast": 1.1,
            },
        )
        config["transform"] = libcamera.Transform(hflip=1, vflip=1)
        self.picam2.configure(config)
        self.jpeg_encoder = JpegEncoder(q=70)

        self.picam2.start_recording(encoder=self.jpeg_encoder, output=FileOutput(self.output))

    def cleanup(self) -> None:
        if self.picam2:
            try:
                self.picam2.stop_recording()
                self.picam2.close()
            except Exception as e:
                print(f"Erreur à l'arrêt de la caméra: {e}")
            self.picam2 = None
            with self.output.condition:
                self.output.condition.notify_all()  # libère les flux vidéo en attente d'une image


# Créer une instance unique
camera_manager = CameraManager()


# Attente entre deux recherches de la manette, en secondes
RECONNECT_DELAY = 2.0


def follow_joystick() -> None:
    """Suit la manette tant qu'elle est là, et arrête le robot quand elle disparaît."""
    global joystick_speed, joystick_steering, joystick_connected
    try:
        for event in joystick.read_events():
            joystick_connected = True
            if not joystick_active or event["type"] != 2:  # seuls les axes conduisent
                continue

            if event["number"] == 2:  # Axis 2 (steering left/right)
                joystick_steering = event["value"] / 32767.0  # Normalize to [-1, 1]
            elif event["number"] == 3:  # Axis 3 (speed forward/backward)
                joystick_speed = event["value"] / 32767.0  # Normalize to [-1, 1]
            else:
                continue
            with drive_lock:
                if stopping.is_set():
                    break
                robot.steer(joystick_speed, joystick_steering)

            # To make sure we don,t overload the CPU
            time.sleep(0.01)
    finally:
        # Sans manette, ne rien arrêter : le robot est peut-être conduit par la page.
        if joystick_connected:
            joystick_connected = False
            joystick_speed = joystick_steering = 0.0
            robot.stop()


def joystick_control() -> None:
    """Attend la manette, la suit, et l'attend de nouveau si elle disparaît."""
    while not stopping.is_set():
        try:
            follow_joystick()
        except Exception as e:  # une erreur passagère de la carte moteur, par exemple
            print(f"Erreur pendant la conduite à la manette : {e}")
        stopping.wait(RECONNECT_DELAY)


# Modifier generate_videostream pour utiliser camera_manager
def generate_videostream() -> Iterator[bytes]:
    try:
        while camera_manager.picam2 is not None:
            with camera_manager.output.condition:
                if not camera_manager.output.condition.wait(timeout=2.0):
                    continue
                frame = camera_manager.output.frame
                if frame is None:
                    continue

            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n"
                b"Content-Length: " + f"{len(frame)}".encode() + b"\r\n"
                b"\r\n" + frame + b"\r\n"
            )
    except Exception as e:
        print(f"Erreur de streaming: {e}")
        camera_manager.cleanup()


@app.get("/")
async def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "index.html")


@app.get("/video_feed")
async def video_feed() -> StreamingResponse:
    return StreamingResponse(
        generate_videostream(), media_type="multipart/x-mixed-replace; boundary=frame"
    )


# Images envoyées sans attendre la confirmation de la page. Une seule ferait chuter la cadence
# au rythme des allers-retours du Wi-Fi ; un grand nombre ferait voir le passé après une coupure.
FRAMES_IN_FLIGHT = 3


@app.websocket("/video")
async def video_websocket(websocket: WebSocket) -> None:
    """Envoie la vidéo à une page, qui confirme chaque image affichée par un message."""
    await websocket.accept()
    slots = asyncio.Semaphore(FRAMES_IN_FLIGHT)

    async def send_frames() -> None:
        output = camera_manager.output
        seen = 0
        while True:
            await slots.acquire()
            frame = None
            while frame is None:
                seen, frame = await asyncio.to_thread(output.wait_for_frame, seen, timeout=0.5)
            await websocket.send_bytes(frame)

    try:
        async with asyncio.TaskGroup() as tasks:
            sender = tasks.create_task(send_frames())
            async for _ in websocket.iter_text():
                slots.release()
            sender.cancel()
    except* WebSocketDisconnect:
        pass  # la page est partie pendant un envoi


# Un robot en mouvement s'arrête après ce silence, en secondes. La page répète sa commande
# toutes les 50 ms : trop court, un simple ralentissement du Wi-Fi l'arrêterait.
SILENCE_LIMIT = 1.0

# Délai entre deux états envoyés à la page, en secondes. La page croit la liaison perdue après
# 1,5 s sans message : en garder plusieurs dans ce délai.
STATE_PERIOD = 0.5


async def report_state(websocket: WebSocket) -> None:
    """Dit régulièrement à la page ce qui peut conduire le robot."""
    with suppress(WebSocketDisconnect):
        while True:
            await websocket.send_json(
                {"motors": not robot._dummy, "controller": joystick_connected}
            )
            await asyncio.sleep(STATE_PERIOD)


async def follow_commands(websocket: WebSocket) -> None:
    """Exécute les commandes de la page, et arrête le robot si elle se tait en roulant."""
    moving = False
    while True:
        try:
            data = await asyncio.wait_for(
                websocket.receive_json(), timeout=SILENCE_LIMIT if moving else None
            )
        except TimeoutError:
            print("Liaison silencieuse : arrêt du robot.")
            robot.stop()
            moving = False
            continue

        if "command" in data:
            cmd = data["command"]
            value = data.get("value", 0.5)

            if cmd == "steer":
                speed = data.get("speed", 0.3)
                direction = data.get("direction", 0)
                robot.steer(speed, direction)
                moving = True
            elif cmd in ["forward", "backward", "left", "right"]:
                getattr(robot, cmd)(value)
                moving = True
            elif cmd == "stop":
                robot.stop()
                moving = False

            await websocket.send_json({"status": "ok", "command": cmd, "value": value})


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """Relie une page au robot, et arrête le robot dès que cette page part."""
    await websocket.accept()
    reporter = asyncio.create_task(report_state(websocket))
    try:
        await follow_commands(websocket)
    except WebSocketDisconnect:
        pass  # la page est partie
    except Exception as e:
        print(f"WebSocket error: {e}")
    finally:
        reporter.cancel()
        robot.stop()


# Modifier le démarrage pour n'utiliser qu'un seul worker
if __name__ == "__main__":
    # Read the joystick in a separate thread
    threading.Thread(target=joystick_control, daemon=True).start()
    uvicorn.run(
        app,  # et non "app:app", qui chargerait ce module une seconde fois
        host="0.0.0.0",  # noqa: S104 - le robot se pilote depuis le réseau local
        port=5000,
        reload=False,
        workers=1,  # Réduit à 1 worker
        loop="uvloop",
        timeout_graceful_shutdown=1,  # un flux vidéo ouvert ne se termine jamais de lui-même
    )
