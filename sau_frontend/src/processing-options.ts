export const processingGroups = [
  {
    key: "speedEnabled",
    label: "轻微变速",
    hint: "在设定范围内调整播放速度",
    fields: [
      {
        key: "speedMin",
        label: "最慢",
        min: 0.5,
        max: 2,
        step: 0.01,
        unit: "倍",
      },
      {
        key: "speedMax",
        label: "最快",
        min: 0.5,
        max: 2,
        step: 0.01,
        unit: "倍",
      },
    ],
  },
  {
    key: "cropEnabled",
    label: "画面裁剪",
    hint: "按比例裁剪边缘画面",
    fields: [
      {
        key: "cropPercentMin",
        label: "最少",
        min: 0,
        max: 10,
        step: 0.1,
        unit: "%",
      },
      {
        key: "cropPercentMax",
        label: "最多",
        min: 0,
        max: 10,
        step: 0.1,
        unit: "%",
      },
    ],
  },
  {
    key: "pinkFilterEnabled",
    label: "粉色滤镜",
    hint: "轻微调整画面色调",
    fields: [
      {
        key: "pinkFilterStrength",
        label: "滤镜强度",
        min: 0,
        max: 1,
        step: 0.01,
        unit: "",
      },
    ],
  },
  {
    key: "frameDropEnabled",
    label: "随机抽帧",
    hint: "按设定强度抽取部分帧",
    fields: [
      {
        key: "frameDropStrength",
        label: "抽帧强度",
        min: 0,
        max: 0.2,
        step: 0.01,
        unit: "",
      },
    ],
  },
  {
    key: "edgeGuardEnabled",
    label: "边缘保护",
    hint: "保护画面边缘区域",
    fields: [
      {
        key: "edgeGuardPixels",
        label: "保护宽度",
        min: 0,
        max: 32,
        step: 1,
        unit: "像素",
      },
    ],
  },
];
