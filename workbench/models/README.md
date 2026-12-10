# 本地模型

| 文件 | 用途 | 来源 / 许可 |
| --- | --- | --- |
| `face_detection_yunet_2023mar.onnx` | 人脸检测（图片库自动打码、IMG 标注前打码），OpenCV `FaceDetectorYN` 加载，CPU 即可 | [opencv/face_detection_yunet](https://huggingface.co/opencv/face_detection_yunet)（原始模型 [ShiqiYu/libfacedetection.train](https://github.com/ShiqiYu/libfacedetection.train)），MIT，见 `YUNET_LICENSE` |
| `face_real_text.npy` | 真人判断的文字向量（「真人的脸」「佛像」「蜡像」「石像」…22 条描述，顺序见 `core/face_real.py` 的 REAL + FAKE），CLIP 文字编码器预先算好 | 由 OpenAI CLIP ViT-B/32 文字编码器算出，MIT |
| `clip_vit_b32_vision_quantized.onnx`（**不进仓库**） | 真人判断的图像编码器（onnxruntime，CPU），佛像 / 石像 / 蜡像 / 雕塑的脸不打码 | [Xenova/clip-vit-base-patch32](https://huggingface.co/Xenova/clip-vit-base-patch32)（OpenAI CLIP），MIT；第一次检测时自动下载（先 hf-mirror.com，再 huggingface.co；环境变量 `HF_ENDPOINT` 可指定），或 `python run.py faces --get-model`；sha256 `583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299` |

人脸检测模型随仓库提供，运行时不联网；真人判断的图像编码器约 88 MB，第一次用时下载一次（下载不了时检测到的脸都打码）。sha256：`8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`
