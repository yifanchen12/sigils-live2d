# Sigils & Oaths · 立绘 Live2D-lite

把《纹章与誓约》的 84 张立绘做成会呼吸、会摆身、会转头跟视的动态立绘，并把**全部 84 张全尺寸立绘塞进游戏本体**（贴图换成自走帧动画，不改一行脚本、不改一个场景）。

> A pseudo-Live2D rig pipeline for a Godot 4 game's character art: baked edge-weight maps + anchors, a WebGL2 vertex-warp viewer, and an in-game patch that swaps a portrait texture for a self-advancing `AnimatedTexture`. No Cubism, no `.moc3`, no engine source needed.

![动作证明](docs/proof_filmstrip.png)

---

## 这是什么 / 不是什么

| | |
| --- | --- |
| **是** | 单张平图 + 顶点着色器网格变形（伪 Live2D，靠权重揉顶点）；网页实时版 + 游戏内烘焙帧版 |
| **不是** | 真 Live2D。原图 512×512 单层合并图，没有眼白/瞳孔/嘴的独立图层，所以**不眨眼、不口型**；也没有 `.moc3`（Cubism 官方二进制，只能 Editor 导出） |

想要完整的 Live2D 能力（换装、表情、动作混合），只能按 PSD 分层重绑 Cubism——这套图可以当分层底稿，但每张要手工补遮挡区。

---

## 1. 网页版（实时，可校准）

必须走 HTTP，`file://` 下 WebGL 读贴图会被污染。

```bash
python -m http.server 8765 --bind 127.0.0.1
# 打开 http://127.0.0.1:8765/index.html
```

Windows 双击 `start.bat` 也行。操作：鼠标移动转头跟视，`←/→` 换角色，`R` 复位，右侧滑杆调呼吸/身摆/头部/发丝/速度，`骨架` 叠加网格与锚点。

复用别人的模型：`index.html?id=58`。全部参数见文末。

## 2. 游戏内版（把动画打进 pck）

成品是「原版 exe + 改过的 pck」，双击即玩：标题界面那张 艾琳·破晓 会自己动，**全部 84 张全尺寸立绘（`assets/art/characters/v3/full/*.png`）都已换装**，进到会画它们的界面（人物档案／军令招募等）就各自在呼吸。

```bash
# 一批全做（推荐）：定锚点 → 烘焙 → 帧 ctex → AnimatedTexture → 一次性重打
python tools/build_all.py --src SigilsAndOaths.pck --index pck_index.json --dump pck_raw \
    --portraits extract --work work/all --out SigilsAndOaths-mod.pck \
    --frames 6 --loop 2.4 --lossy 88

# 单个角色手工版（已有 rig.json 时）
python tools/bake_anim.py portrait.png --rig rig.json --out frames/ --frames 6 --loop 2.4
python tools/make_mod.py make_mod.json
```

原理：Godot 的 `AnimatedTexture` 是一种会自己换帧的 `Texture2D`。把立绘的 `.import` 指向一个 `AnimatedTexture` 文本资源（`.tres`），再把烘焙好的帧当作 `.ctex` 加进包里，**显示逻辑一个字节都不用改**。实测已通过（见 §5）。

`build_all.py` 干什么：

1. 遍历 `v3/full/*.png.import`，从 `.import` 里读 uid 和原 `.ctex` 路径（`.ctex` 头里带 w/h，正好当帧贴图的模板头）
2. `rig_auto.py` 逐张自动检测锚点（肤色 + 「成对暗斑=眼睛」判据；失败走躯干中轴兜底），坐标是整张图的像素空间
3. `bake_anim.py` 烘 6 帧（相位 0、1/6…5/6，与 24 帧版的第 0、4、8… 帧同姿态）
4. 每帧压成有损 WebP `.ctex`（quality 88，≈114 KB/帧，PSNR ≈ 37 dB，alpha 无损），写 `.tres`，改 `.import`（`path=` → tres、`type` 放宽为 `Texture2D`）
5. 把所有替换/新增写进 `pack_job.json`，调 `pck_pack.py --job` **一次性重打**（命令行会被 Windows 32767 字符上限卡住，所以走清单文件）

> **帧数建议：游戏内只用 6 帧**。原因是这套构建里 `AnimatedTexture` 实际每 ~1.1 s 才推进一帧、且 `speed` 不生效（§5 实测），24 帧会在游戏里变成 20 多秒一循环、看起来像静止。6 帧 ≈ 6.6 s 一个呼吸周期，观感正好。网页版仍用满 24 帧 / 60 fps。

## 3. 原理

一次性烘焙 + 运行时纯着色器，浏览器里没有 CPU 蒙皮开销。

**烘焙**（`build_rig.py`）

- 切图：`cast-XX.png` 每张横排 3 个角色（512 px 一道），29 张 → 84 个 `models/c00..c83.png`
- 权重图：肤色/轮廓掩膜 → `MinFilter(9)` 腐蚀 → 高斯模糊 → 1/4 分辨率单通道 PNG（R = 到轮廓的距离），运行时双线性拉起
- 锚点：头椭圆（中心+横纵半径）、颈点、胯点
  - 头：`eyes_in()` 在头部窗口逐行找成对暗斑（真脸必有眼，花枝/旗徽没有），要求窗口肤色占比 ≥0.20、眼距 `0.055W~0.32W`、面积比 ≤4
  - 颈：下巴下方 7% 身高带内肤色像素的 x 中位数
  - 胯：62% 身高处、45%~80% 带的肤色均值 x

**运行时**（`index.html`，WebGL2，44×44 网格）

- `wHead` = 椭圆权重 × 颈线上下 smoothstep → 顶点归头还是归身体
- 呼吸：up 方向 1.6% 缩放，头部衰减 35%
- 身摆：绕胯的角度剪切，权重随高度渐变（脚几乎不动）
- 转头：绕「摆身后的颈点」旋转 + 视线平移
- 发丝：权重图 R 通道驱动的行波，头部增强
- 预乘 alpha 混合，边缘不发黑

**游戏内烘焙**（`bake_anim.py`）把同一套公式换成「逆向映射 + 双线性采样」：对每个输出像素定点迭代反解 `F(p)=q`，8 次收敛；参数曲线全部取 loop 的整数倍频率，首尾无缝。

## 4. 从零到成品

```bash
# 1) 拆包：写索引 + 导出全部文件 + 剥 .ctex
python tools/pck_list.py SigilsAndOaths.pck 805 tools/pck_index.json
python tools/pck_dump.py SigilsAndOaths.pck tools/pck_index.json pck_raw
python tools/extract_ctex.py SigilsAndOaths.pck tools/pck_index.json extract

# 2) 切图 + 烤权重 + 写锚点（人工校准值读 rig_overrides.json）
SIGILS_EXTRACT=extract SIGILS_MODELS=models python tools/build_rig.py

# 3) 缩略图 / 锚点检视图
python tools/make_thumbs.py
python tools/debug_big.py 0 42      # -> docs/debug_anchors_big.png
```

`build_rig.py` 会打印 `built 84 models · skin-anchored 66 fallback 0 manual 18`，`fallback` 应为 0。

## 5. 游戏内合并：实测结论

| 步骤 | 结果 |
| --- | --- |
| 重打包 `tools/pck_pack.py` | **原包逐字节相同**（`--verify` 自检 sha256），805 → 812 条目 |
| `.import` 指向 `.tres` | ✅ 生效。`--verbose` 日志里 `res://assets/art/characters/v3/full/warden.png` 被 remap 到 `res://anim/warden_live.tres`，6 帧 `.ctex` 全部 `Completed load`，零解析报错 |
| 帧贴图格式 | 新加的 `.ctex` 必须声明为 `type="CompressedTexture2D"`，写成 `Texture2D` 会 `No loader found` |
| 动画是否真的在动 | ✅ 三重验证：纯色探针 6 色依次循环 → 4 帧真实烘焙帧相位切换 → **84 张成品**在录制画面里逐帧可测（单次换帧 0.8~14.5 万像素变化，立绘框内 ≈6.8%） |
| 换帧节奏 | ⚠️ 实测 **~1.1 s 一帧**，与 `.tres` 里的 `speed`（1 / 2 / 10 都试过）无关 |
| 覆盖面 | 84/84 全尺寸立绘（`v3/full/*.png`）全部换装，锚点 84 张全部走肤色+眼睛判据（无兜底）；标题页那张和「共誓档案」里的两张都实测在动 |

![游戏内 6 帧循环](docs/ingame_proof.png)

（`docs/ingame_loop.gif` 是按实测节奏播放的 GIF；`docs/ingame_proof.png` 是同一段录制里 6 个相位的 5 连排。可以看到剑、红幡、发束、披风的相对位置在变。）

![共誓档案里另一名角色](docs/ingame_archive.png)

（`docs/ingame_archive.gif`：换到「共誓档案 → 维洛·赤烬」，两块立绘同样在动，一次换帧立绘框内 6.8% 像素变化——说明不只标题页那 4 个人被换掉了。）

**实打实的账单**：84 角色 × 6 帧 = 504 张 `.ctex`，共 62.6 MB（平均 130 KB/帧），pck 从 392.5 MB → **437.0 MB**（条目 805 → 1393）；一次全量烘焙约 30 分钟（单张 ≈16 s：烘焙 6 帧 + 有损 WebP 编码），重打包一次 ≈2 分钟。

**为什么 `speed` 不起作用**：`AnimatedTexture` 只有在承载它的 `CanvasItem` 真正重绘（`_draw`）时才有机会推进，而这套 UI 对该立绘节点的重绘节奏本身是 ~1 s 一次（录制里把鼠标大幅绕圈、把「画面动效」从简化动画切到完整，都没有让推进变快）。于是「推进速率 = 游戏自己的重绘速率」，`speed` 只决定「这一帧是不是够久该换」，挡在 1 s 的节拍上就永远只是 +1 帧。结论：**别指望在成品包里调 `speed` 调出流畅动画，靠选帧数适配节奏**。

坑与要点：

- `pck_pack.py` 把每个文件写在它**原来的偏移**上，新文件追加到尾部，所以未改动的字节一个都不动
- 帧贴图尺寸必须与目标贴图完全一致（GST2 头里写着 w/h），否则会画歪；`ctex_pack.py` 会拦住
- `.tres` 里 `ext_resource` 的类型必须是构造类的实际类型（`CompressedTexture2D`），不是基类；`id` 要写成 `1_a` 这种 `<int>_<tag>`，写 `f0` 会 `Parse Error: Expected identifier`
- `.import` 的 `type=` 要放宽成 `"Texture2D"`（保留 `CompressedTexture2D` 会解析失败）
- `AnimatedTexture` 的 `frame_N/texture` 属性即使写错也不会报错——`ext_resource` 会被“照常加载”，所以「24 帧全部 Completed load」不等于「24 帧都挂上了」，得靠画面来验
- 包会变大：无损 WebP 单帧要 200~500 KB（24 帧/角色 ≈ 9 MB），84 人全上必须切开——成品用 `--lossy 88`，单帧 130 KB、PSNR ≈ 37 dB，alpha 仍无损

**更好的一条路**：如果手上有 Godot 工程源码，别用烘焙帧——直接挂一个 `ShaderMaterial`（网格在 `MeshInstance2D`/自定义 `CanvasItem` 上），参数用 `TIME` 驱动，效果更细腻也不占包体。本次因为只有导出包，才走贴图替换。

## 6. 校准

自动检测吃下 66/84，其余 18 张是道具挡脸 / 冷色皮肤 / 侧脸，用人工值兜底（已烘焙进 `models/index.json`）。
自己改：开 `校准模式` → 点「头心」点头中心、「头径」点左右与下巴、「颈」「胯」定轴心 → 即时生效存 localStorage → `导出 overrides` → 合并进 `rig_overrides.json` → 重跑 `build_rig.py`。
`?reset=1` 清空本地覆盖，只看烘焙值；`anchor:"manual"` 会跳过自动椭圆的 ×1.08 膨胀，保证浏览器与烘焙值几何一致。

已校准：`c02 c06 c13 c14 c20 c29 c36 c40 c42 c45 c48 c55 c57 c58 c62 c63 c67 c78`。

## 7. 已知限制

- 无眨眼 / 无口型：平图无分层
- 发丝飘动是正弦行波，不是物理；大摆幅下细发会抖
- 贴头部的道具（枝、星盘）在权重图上和头连成一片，极端姿态会跟着歪
- 网格位移超过原图边缘约 3% 会拉薄，滑杆刻意卡在范围内
- 游戏内版是循环动画，不跟随鼠标（要跟鼠标得改脚本，那就不是「零脚本合并」了）
- 游戏内换帧被引擎/UI 的重绘节奏卡在 ~1.1 s 一帧，所以只能用 6 帧做慢呼吸；`speed` 无效，详见 §5

## 8. URL 参数

```
?id=58          角色 0-83
&breathe&sway&head&flutter&speed    0-1 幅度
&bones=1        骨架叠加
&idle=0&look=0  关待机 / 关视线跟随
&lookx&looky    -1~1 固定视线
&pause=1.10     冻结相位（截帧用）
&cal=1          直接进校准
&reset=1        清空本地校准
```

## 9. 文件

```
index.html              查看器（自包含，无 CDN）
start.bat               起服务并开浏览器
models/                 84 张立绘 + wmap/ + index.json
thumbs/                 选择条缩略图
docs/                   动作证明、总览、84 张锚点检视图（anchors_all84.png）、游戏内实录（ingame_proof/ingame_archive）
tools/                  全管线：拆包→切图→烘焙→校准→重打 pck→游戏内 mod
                        build_all.py 一次打 84 张；rig_auto.py 单张自动定锚点
rig_overrides.json      18 个人工锚点
```

> 打好的 `SigilsAndOaths.pck`（约 383 MB）和原版 pck/exe 都不在仓库里（`*.pck` 已在 `.gitignore` 中）：素材版权不在我这边，也超出 GitHub 单文件建议体积。mod 用法就是 `mod/game/` 下「原版 exe + 新 pck」放一起，双击 exe 即可（见 §5）。

## 10. 素材与许可

代码 MIT（见 `LICENSE`）。`models/`、`thumbs/`、`docs/` 里的立绘版权归《纹章与誓约》项目所有，本仓库仅为技术演示，**未获得再分发授权**；拿去商用/二次发布前请自行确认。
