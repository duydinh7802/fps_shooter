class_name Swat
extends Humanoid

@export var profile: SwatProfile

var display_name := "Swat"


func _ready() -> void:
	if profile:
		_apply_profile()
	super()  # Humanoid._ready: gắn modifier vào skeleton của model đang có


func _apply_profile() -> void:
	display_name = profile.display_name
	if profile.model_scene:
		set_model(profile.model_scene.instantiate())
