import dearpygui.dearpygui as dpg
from image_processing import utility

PANEL_CONFIGS = (
    {
        "parent_tag": "OriginalImagePanel",
        "image_tag": "OriginalImage",
        "texture_tag": "Original_Image_Texture",
        "is_dynamic": False,
    },
    {
        "parent_tag": "TransformedImagePanel",
        "image_tag": "TransformedImage",
        "texture_tag": "Transformed_Image_Texture",
        "is_dynamic": True,
    },
    {
        "parent_tag": "SimulationPanel",
        "image_tag": "FinalGCodeImage",
        "texture_tag": "Final_GCode_Texture",
        "is_dynamic": True,
    },
)

_image_state = {
    "width": 0,
    "height": 0,
    "cv_image": None,
}


def get_image_size():
    """Zwraca wymiary (width, height) aktualnie wczytanego obrazu."""
    return _image_state["width"], _image_state["height"]


def get_cv_image():
    """Zwraca wczytaną macierz obrazu OpenCV (BGR)."""
    return _image_state["cv_image"]


def _ensure_registry(registry_tag):
    """Tworzy ukryty rejestr tekstur, jeśli jeszcze nie istnieje."""
    if not dpg.does_item_exist(registry_tag):
        with dpg.texture_registry(tag=registry_tag, show=False):
            pass


def set_panel_image(parent_tag, image_tag, texture_tag, width, height, data, is_dynamic=False):
    """Tworzy lub podmienia teksturę oraz osadza widżet obrazu w kontenerze `parent_tag`."""
    registry_tag = "Dynamic_Texture_Registry" if is_dynamic else "Texture_Registry"
    _ensure_registry(registry_tag)

    if dpg.does_item_exist(image_tag):
        dpg.delete_item(image_tag)
    if dpg.does_item_exist(texture_tag):
        dpg.delete_item(texture_tag)

    if is_dynamic:
        dpg.add_raw_texture(
            width=width,
            height=height,
            default_value=data,
            format=dpg.mvFormat_Float_rgba,
            parent=registry_tag,
            tag=texture_tag,
        )
    else:
        dpg.add_static_texture(
            width=width,
            height=height,
            default_value=data,
            parent=registry_tag,
            tag=texture_tag,
        )

    dpg.add_image(
        texture_tag,
        parent=parent_tag,
        tag=image_tag,
        user_data=(width, height),
    )


def update_texture(texture_tag, data):
    """Aktualizuje bufor istniejącej tekstury dynamicznej w pamięci."""
    if dpg.does_item_exist(texture_tag):
        dpg.set_value(texture_tag, data)


def _on_image_selected(sender, app_data, user_data):
    """Callback wywoływany po wybraniu pliku obrazu w oknie dialogowym."""
    file_path = app_data.get("file_path_name")
    if not file_path:
        return

    image_data = dpg.load_image(file_path)
    cv_image = utility.load_cv(file_path)
    if image_data is None or cv_image is None:
        print(f"ERROR: Failed to load file {file_path}")
        return

    width, height, _, data = image_data

    _image_state["cv_image"] = cv_image
    _image_state["width"] = width
    _image_state["height"] = height

    if dpg.does_item_exist("ImageResolutionText"):
        dpg.set_value("ImageResolutionText", f"Rozdzielczość: {width} x {height} px")

    blank_buffer = utility.create_image_buffer(width, height)

    for panel in PANEL_CONFIGS:
        buffer = blank_buffer if panel["is_dynamic"] else data
        set_panel_image(width=width, height=height, data=buffer, **panel)

    if user_data:
        user_data(None, None, None)


def setup_image_system(resize_callback):
    """Inicjalizuje rejestry tekstur oraz ukryte okno wyboru plików."""
    _ensure_registry("Texture_Registry")
    _ensure_registry("Dynamic_Texture_Registry")

    with dpg.file_dialog(
        show=False,
        callback=_on_image_selected,
        user_data=resize_callback,
        tag="FileDialog",
        width=750,
        height=450,
    ):
        dpg.add_file_extension("Image files (*.png *.jpg *.jpeg){.png,.jpg,.jpeg}", color=(255, 255, 255, 255))
        dpg.add_file_extension(".*", color=(255, 255, 255, 255))