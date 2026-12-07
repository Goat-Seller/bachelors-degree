import inspect
import queue
import threading
import dearpygui.dearpygui as dpg
from gui import image_manager
from image_processing import processing_worker
from trajectory import drawing_simulator

gcode_queue = queue.Queue()
active_worker_thread = None


def _drain_queue_to_texture(target_queue: queue.Queue, texture_tag: str) -> None:
    """Nieblokująco opróżnia kolejkę i przesyła najnowszą klatkę do tekstury DPG."""
    latest_data = None
    while not target_queue.empty():
        try:
            _, _, latest_data = target_queue.get_nowait()
        except queue.Empty:
            break

    if latest_data is not None:
        image_manager.update_texture(texture_tag, latest_data)


def _clear_queue(target_queue: queue.Queue) -> None:
    """Usuwa zaległe elementy z kolejki międzywątkowej."""
    while not target_queue.empty():
        try:
            target_queue.get_nowait()
        except queue.Empty:
            break


def process_queues() -> None:
    """Wywoływane w każdej klatce pętli głównej w main.py."""
    _drain_queue_to_texture(processing_worker.frame_queue, "Transformed_Image_Texture")
    _drain_queue_to_texture(drawing_simulator.simulation_queue, "Final_GCode_Texture")

    while not gcode_queue.empty():
        try:
            gcode_text = gcode_queue.get_nowait()
            if dpg.does_item_exist("GCodeOutput"):
                dpg.set_value("GCodeOutput", gcode_text)
        except queue.Empty:
            break


def open_file_dialog_callback(sender=None, app_data=None, user_data=None) -> None:
    """Otwiera okno wyboru pliku po kliknięciu 'Wczytaj obraz...' w Zakładce 1."""
    if dpg.does_item_exist("FileDialog"):
        dpg.show_item("FileDialog")


def start_processing_callback(sender=None, app_data=None, user_data=None) -> None:
    """Uruchamia przetwarzanie obrazu i generowanie trajektorii w wątku roboczym."""
    global active_worker_thread

    cv_img = image_manager.get_cv_image()
    if cv_img is None:
        print("[INFO] Najpierw wczytaj obraz w Zakładce 1.")
        return

    if active_worker_thread is not None and active_worker_thread.is_alive():
        print("[INFO] Przetwarzanie jest już w toku.")
        return

    _clear_queue(processing_worker.frame_queue)
    _clear_queue(drawing_simulator.simulation_queue)
    _clear_queue(gcode_queue)

    # Dopasowanie liczby argumentów do aktualnej sygnatury w processing_worker.py
    worker_params = inspect.signature(processing_worker.background_processing_worker).parameters
    worker_args = (cv_img, gcode_queue) if len(worker_params) >= 2 else (cv_img,)

    active_worker_thread = threading.Thread(
        target=processing_worker.background_processing_worker,
        args=worker_args,
        daemon=True,
    )
    active_worker_thread.start()