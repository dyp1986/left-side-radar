// 由 daily_scan.py 自动生成
module.exports = {
  "generated_at": "2027-01-01 09:57:30",
  "as_of": "2026-12-31",
  "count": 4,
  "stage": "watch",
  "scan_date": "2027-01-01",
  "today_empty": false,
  "today": [
    {
      "code": "000969.SZ",
      "name": "安泰科技",
      "sector": "全市场",
      "date": "2026-12-31",
      "close": 15.91,
      "change_pct": 2.18,
      "score": 82.0,
      "grade": "A",
      "passed_count": 6,
      "signals": [
        {
          "key": "shrink_volume",
          "name": "缩量整理 / 地量横盘",
          "passed": true,
          "score": 19.0,
          "max_score": 20,
          "detail": "5日均量/20日均量=0.95（温和缩量）；5日均量/20日峰量=0.57；近5日平均振幅=4.02%"
        },
        {
          "key": "ma_flat",
          "name": "均线粘合 / 均价线走平",
          "passed": false,
          "score": 4.0,
          "max_score": 15,
          "detail": "MA5/10/20离散度=2.00%"
        },
        {
          "key": "price_position",
          "name": "股价贴近均价线 / 重心上移",
          "passed": true,
          "score": 15.0,
          "max_score": 15,
          "detail": "偏离MA5=+2.63%；股价贴近MA5运行；MA5≥MA20，重心上移（25日线5日斜率+0.62%/日）"
        },
        {
          "key": "platform_high",
          "name": "平台整理 / 接近阶段新高",
          "passed": true,
          "score": 12.0,
          "max_score": 15,
          "detail": "距60日高点=1.18%；平台天数=18天；连涨=1天"
        },
        {
          "key": "trend_alignment",
          "name": "短中期均线多头排列",
          "passed": true,
          "score": 10.0,
          "max_score": 10,
          "detail": "MA5=15.50 MA10=15.49 MA20=15.20"
        },
        {
          "key": "capital_inflow",
          "name": "主力资金持续净流入",
          "passed": true,
          "score": 10,
          "max_score": 10,
          "detail": "近6日净流入天数=5"
        },
        {
          "key": "theme_strength",
          "name": "板块题材处于风口",
          "passed": true,
          "score": 12.0,
          "max_score": 15,
          "detail": "板块强度=83；人气值=6864"
        }
      ],
      "indicators": {
        "ma5": 15.5,
        "ma10": 15.49,
        "ma20": 15.2,
        "ma25": 15.01,
        "vol_ratio_5_20": 0.95,
        "amplitude_5": 4.02,
        "distance_to_high60": 1.18,
        "ma25_slope_5": 0.621,
        "platform_days": 18,
        "up_days_streak": 1
      },
      "capital_net_inflow_days": 5,
      "sector_strength": 83,
      "popularity": 6864,
      "type": "latest"
    },
    {
      "code": "300628.SZ",
      "name": "亿联网络",
      "sector": "全市场",
      "date": "2026-12-31",
      "close": 49.5,
      "change_pct": 2.4,
      "score": 73.0,
      "grade": "B",
      "passed_count": 6,
      "signals": [
        {
          "key": "shrink_volume",
          "name": "缩量整理 / 地量横盘",
          "passed": true,
          "score": 19.0,
          "max_score": 20,
          "detail": "5日均量/20日均量=0.91（温和缩量）；5日均量/20日峰量=0.44；近5日平均振幅=3.85%"
        },
        {
          "key": "ma_flat",
          "name": "均线粘合 / 均价线走平",
          "passed": false,
          "score": 0.0,
          "max_score": 15,
          "detail": "MA5/10/20离散度=6.34%"
        },
        {
          "key": "price_position",
          "name": "股价贴近均价线 / 重心上移",
          "passed": true,
          "score": 11.0,
          "max_score": 15,
          "detail": "偏离MA5=+4.45%；MA5≥MA20，重心上移（25日线5日斜率+0.70%/日）"
        },
        {
          "key": "platform_high",
          "name": "平台整理 / 接近阶段新高",
          "passed": true,
          "score": 15,
          "max_score": 15,
          "detail": "距60日高点=2.56%；平台天数=7天；连涨=2天；接近/突破20日高点"
        },
        {
          "key": "trend_alignment",
          "name": "短中期均线多头排列",
          "passed": true,
          "score": 10.0,
          "max_score": 10,
          "detail": "MA5=47.39 MA10=46.32 MA20=44.57"
        },
        {
          "key": "capital_inflow",
          "name": "主力资金持续净流入",
          "passed": true,
          "score": 6,
          "max_score": 10,
          "detail": "近6日净流入天数=3"
        },
        {
          "key": "theme_strength",
          "name": "板块题材处于风口",
          "passed": true,
          "score": 12.0,
          "max_score": 15,
          "detail": "板块强度=92；人气值=7025"
        }
      ],
      "indicators": {
        "ma5": 47.39,
        "ma10": 46.32,
        "ma20": 44.57,
        "ma25": 44.13,
        "vol_ratio_5_20": 0.91,
        "amplitude_5": 3.85,
        "distance_to_high60": 2.56,
        "ma25_slope_5": 0.695,
        "platform_days": 7,
        "up_days_streak": 2
      },
      "capital_net_inflow_days": 3,
      "sector_strength": 92,
      "popularity": 7025,
      "type": "latest"
    },
    {
      "code": "002624.SZ",
      "name": "完美世界",
      "sector": "全市场",
      "date": "2026-12-31",
      "close": 9.21,
      "change_pct": 2.56,
      "score": 71.0,
      "grade": "B",
      "passed_count": 6,
      "signals": [
        {
          "key": "shrink_volume",
          "name": "缩量整理 / 地量横盘",
          "passed": true,
          "score": 20,
          "max_score": 20,
          "detail": "5日均量/20日均量=0.76（缩量）；5日均量/20日峰量=0.37；近5日平均振幅=2.62%"
        },
        {
          "key": "ma_flat",
          "name": "均线粘合 / 均价线走平",
          "passed": true,
          "score": 15.0,
          "max_score": 15,
          "detail": "MA5/10/20离散度=1.13%；均线粘合；25日线走平（5日斜率+0.09%/日）"
        },
        {
          "key": "price_position",
          "name": "股价贴近均价线 / 重心上移",
          "passed": true,
          "score": 8.0,
          "max_score": 15,
          "detail": "偏离MA5=+1.43%；股价贴近MA5运行"
        },
        {
          "key": "platform_high",
          "name": "平台整理 / 接近阶段新高",
          "passed": true,
          "score": 8.0,
          "max_score": 15,
          "detail": "距60日高点=20.60%；平台天数=19天；连涨=1天"
        },
        {
          "key": "trend_alignment",
          "name": "短中期均线多头排列",
          "passed": false,
          "score": 4.0,
          "max_score": 10,
          "detail": "MA5=9.08 MA10=9.18 MA20=9.17"
        },
        {
          "key": "capital_inflow",
          "name": "主力资金持续净流入",
          "passed": true,
          "score": 6,
          "max_score": 10,
          "detail": "近6日净流入天数=3"
        },
        {
          "key": "theme_strength",
          "name": "板块题材处于风口",
          "passed": true,
          "score": 10.0,
          "max_score": 15,
          "detail": "板块强度=73；人气值=2275"
        }
      ],
      "indicators": {
        "ma5": 9.08,
        "ma10": 9.18,
        "ma20": 9.17,
        "ma25": 9.16,
        "vol_ratio_5_20": 0.76,
        "amplitude_5": 2.62,
        "distance_to_high60": 20.6,
        "ma25_slope_5": 0.086,
        "platform_days": 19,
        "up_days_streak": 1
      },
      "capital_net_inflow_days": 3,
      "sector_strength": 73,
      "popularity": 2275,
      "type": "latest"
    }
  ],
  "watch": [
    {
      "code": "002555.SZ",
      "name": "三七互娱",
      "sector": "全市场",
      "date": "2026-12-31",
      "close": 14.98,
      "change_pct": 2.46,
      "score": 67.0,
      "grade": "B",
      "passed_count": 6,
      "signals": [
        {
          "key": "shrink_volume",
          "name": "缩量整理 / 地量横盘",
          "passed": true,
          "score": 20,
          "max_score": 20,
          "detail": "5日均量/20日均量=0.60（缩量）；5日均量/20日峰量=0.29；近5日平均振幅=2.34%"
        },
        {
          "key": "ma_flat",
          "name": "均线粘合 / 均价线走平",
          "passed": true,
          "score": 8.0,
          "max_score": 15,
          "detail": "MA5/10/20离散度=1.40%；均线粘合"
        },
        {
          "key": "price_position",
          "name": "股价贴近均价线 / 重心上移",
          "passed": true,
          "score": 15.0,
          "max_score": 15,
          "detail": "偏离MA5=+1.92%；股价贴近MA5运行；MA5≥MA20，重心上移（25日线5日斜率+0.24%/日）"
        },
        {
          "key": "platform_high",
          "name": "平台整理 / 接近阶段新高",
          "passed": true,
          "score": 8.0,
          "max_score": 15,
          "detail": "距60日高点=14.60%；平台天数=19天；连涨=1天"
        },
        {
          "key": "trend_alignment",
          "name": "短中期均线多头排列",
          "passed": false,
          "score": 4.0,
          "max_score": 10,
          "detail": "MA5=14.70 MA10=14.73 MA20=14.52"
        },
        {
          "key": "capital_inflow",
          "name": "主力资金持续净流入",
          "passed": true,
          "score": 4,
          "max_score": 10,
          "detail": "近6日净流入天数=2"
        },
        {
          "key": "theme_strength",
          "name": "板块题材处于风口",
          "passed": true,
          "score": 8.0,
          "max_score": 15,
          "detail": "板块强度=60；人气值=4935"
        }
      ],
      "indicators": {
        "ma5": 14.7,
        "ma10": 14.73,
        "ma20": 14.52,
        "ma25": 14.45,
        "vol_ratio_5_20": 0.6,
        "amplitude_5": 2.34,
        "distance_to_high60": 14.6,
        "ma25_slope_5": 0.241,
        "platform_days": 19,
        "up_days_streak": 1
      },
      "capital_net_inflow_days": 2,
      "sector_strength": 60,
      "popularity": 4935,
      "type": "latest"
    }
  ],
  "note": "今天已完成全市场筛选，本次只更新观察池",
  "grade_history": {
    "002555.SZ": [
      {
        "date": "2026-12-31",
        "grade": "B",
        "score": 67.0
      }
    ],
    "000969.SZ": [
      {
        "date": "2026-12-31",
        "grade": "A",
        "score": 82.0
      }
    ],
    "300628.SZ": [
      {
        "date": "2026-12-31",
        "grade": "B",
        "score": 73.0
      }
    ],
    "002624.SZ": [
      {
        "date": "2026-12-31",
        "grade": "B",
        "score": 71.0
      }
    ]
  }
};
