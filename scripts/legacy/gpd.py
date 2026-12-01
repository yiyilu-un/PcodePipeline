from pathlib import Path
import pyogrio

# 修改成你本地 GDB 文件夹的完整路径
gdb_path = Path(
    r"C:\Users\LU04\OneDrive - United Nations\work\BDT2\COD pipeline\global_admin_boundaries_original_historic.gdb"
)

if not gdb_path.exists():
    raise FileNotFoundError(
        f"GDB folder not found: {gdb_path}"
    )

# 查看 GDB 中的所有图层
layers = pyogrio.list_layers(gdb_path)

print("=== Available Layers ===")
for layer_name, geometry_type in layers:
    print(f"Layer: {layer_name}, Geometry: {geometry_type}")

# 查看每个图层有哪些字段
for layer_name, _ in layers:
    info = pyogrio.read_info(
        gdb_path,
        layer=layer_name
    )

    print(f"\n=== {layer_name} ===")
    print("Number of features:", info["features"])
    print("Fields:", info["fields"])
