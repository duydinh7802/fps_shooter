shader_type spatial;
// Vệt đạn: một tấm QuadMesh 1×1, shader kéo dài nó dọc trục bay (−Z của node) và
// xoay quanh trục đó để luôn quay mặt về camera (billboard quanh trục) → nhìn từ trên vẫn thấy rõ.
// Không gán texture: vẽ bằng gradient (đầu sáng, đuôi mờ). Gán tracer_texture + bật use_texture: dùng ảnh VFX.
render_mode unshaded, blend_add, cull_disabled, depth_draw_never, shadows_disabled, skip_vertex_transform;

uniform float width : hint_range(0.0, 0.5, 0.005) = 0.04;     // m, bề ngang vệt
uniform vec4 head_color : source_color = vec4(1.0, 0.95, 0.8, 1.0);   // màu đầu vệt
uniform vec4 tail_color : source_color = vec4(1.0, 0.5, 0.15, 1.0);   // màu đuôi vệt
uniform float intensity : hint_range(0.0, 20.0) = 4.0;       // > 1 → phát sáng (Glow)
uniform float tail_falloff : hint_range(0.1, 5.0) = 1.5;     // lớn = đuôi mờ nhanh

// Texture VFX (bổ sung sau): ảnh vệt nằm NGANG, ĐẦU vệt ở bên PHẢI ảnh, nền đen hoặc có alpha
uniform bool use_texture = false;
uniform sampler2D tracer_texture : source_color, filter_linear_mipmap, repeat_disable;
uniform vec4 texture_tint : source_color = vec4(1.0);

instance uniform float tracer_length = 2.0;   // m, script Tracer đặt mỗi frame (khác nhau từng vệt)

void vertex() {
	vec3 center = MODEL_MATRIX[3].xyz;
	vec3 axis = normalize(-MODEL_MATRIX[2].xyz);                 // hướng bay = −Z của node
	vec3 to_camera = normalize(INV_VIEW_MATRIX[3].xyz - center);
	vec3 side = cross(axis, to_camera);
	if (length(side) < 0.001) {
		side = vec3(1.0, 0.0, 0.0);                               // bay thẳng vào camera
	}
	side = normalize(side);
	// QuadMesh 1×1: VERTEX.x = ngang (−0.5..0.5), VERTEX.y = dọc (+0.5 = đầu vệt)
	vec3 world = center + axis * VERTEX.y * tracer_length + side * VERTEX.x * width;
	VERTEX = (VIEW_MATRIX * vec4(world, 1.0)).xyz;
	NORMAL = normalize((VIEW_MATRIX * vec4(to_camera, 0.0)).xyz);
}

void fragment() {
	float t = 1.0 - UV.y;                          // 0 = đuôi, 1 = đầu
	float across = abs(UV.x - 0.5) * 2.0;          // 0 = giữa, 1 = mép
	vec3 color;
	float alpha;
	if (use_texture) {
		vec4 tex = texture(tracer_texture, vec2(t, UV.x));
		color = tex.rgb * texture_tint.rgb;
		alpha = tex.a * texture_tint.a;
	} else {
		float core = pow(1.0 - smoothstep(0.0, 1.0, across), 2.0);   // lõi sáng, mép mềm
		float along = pow(t, tail_falloff) * smoothstep(1.0, 0.94, t); // đuôi mờ dần, đầu bo tròn
		color = mix(tail_color.rgb, head_color.rgb, t);
		alpha = core * along;
	}
	ALBEDO = color * intensity;
	ALPHA = clamp(alpha, 0.0, 1.0);
}