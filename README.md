# Tokyo Gas Adjustment

Home Assistant 自定义集成，支持通过 HACS 自定义仓库安装。

添加一次集成，就会生成东京电力区域的燃料调整单价传感器，并在每月东京时间10日00:05自动更新。无需配置YAML，无需另外创建自动化。

这是个人制作的集成，与东京Gas官方无隶属关系。

## 功能

- 从东京Gas官网“最新の燃料費調整単価は、こちら”定位PDF，每次重新识别链接，文件名可以变化。
- 提取“東京電力エリア”行最右侧的“合计（A+B）”，保留负号，单位 `JPY/kWh`。
- PDF全部在内存中处理，不写入HA磁盘，不保存PDF文件。HA会正常保存价格和少量账期、来源链接、更新时间等属性。
- 按东京时区调度，不依赖HA、服务器或浏览器设置的时区。
- 每月10日00:05更新一次；首次添加时立即抓取当前账期，10日00:00–00:04首次启动会等到00:05。
- 重启后恢复当前账期价格；如果停机错过月度更新，下次启动补抓。
- 一次请求失败最多尝试三次；持续失败时每小时重试，成功后恢复每月更新。
- 提供中文、日文、英文的添加界面；支持重新加载和卸载。

## 账期规则

此集成按以下固定规则设计（适用于本项目用户的每月10日起算账期）：

| 更新时刻（东京） | 使用的PDF月份 | 对应账期 |
|---|---|---|
| 2026-12-10 00:05 | 2027年1月分 | 2026-12-10 至 2027-01-09 |
| 2027-01-10 00:05 | 2027年2月分 | 2027-01-10 至 2027-02-09 |
| 2027-02-10 00:05 | 2027年3月分 | 2027-02-10 至 2027-03-09 |

会核对PDF标题月份，避免把下个账期的公告提前用于当前账期。若1–9号首次安装、网页已提前公布下期价格，则从同一官网的历史公告目录查找当前账期的实际链接，再核对PDF月份；不猜测文件名。

## 发布到你的GitHub仓库

本包已经按以下地址填写维护者和仓库元数据：

```text
https://github.com/masutsuki/ha-tokyo-gas-adjustment
```

这份文件包不代表仓库已经创建或发布，需要先完成下列步骤：

1. 登录 `masutsuki` 的GitHub账号，创建名为 `ha-tokyo-gas-adjustment` 的公开仓库。
2. 在电脑上解压源码包。把里面的文件和文件夹上传到仓库根目录，包括 `hacs.json`、`README.md`、`LICENSE`、`custom_components`、`tests`、`scripts` 等。
3. 不要只上传ZIP文件，也不要把整个解压外层目录再套在仓库根目录下。
4. 提交后，确认仓库首页直接能看到 `hacs.json` 和 `custom_components`。无需创建Release也可以通过HACS自定义仓库安装，HACS会使用默认分支。

如果选择其他仓库名称，要同步修改 `custom_components/tokyo_gas_adjustment/manifest.json` 中的 `documentation`、`issue_tracker`，并在HACS中使用真实仓库地址。

## 通过HACS安装

要求：Home Assistant 2025.1或更新版本，HA可以连接东京Gas官网和Python依赖下载服务。

1. 打开HACS，点击右上角菜单，选择“自定义仓库 / Custom repositories”。
2. 输入你实际创建好的仓库地址：

   ```text
   https://github.com/masutsuki/ha-tokyo-gas-adjustment
   ```

3. 类型选择“集成 / Integration”，点击添加。
4. 搜索 `Tokyo Gas Adjustment`，下载并重启Home Assistant。
5. 进入“设置 → 设备与服务 → 添加集成”，搜索 `Tokyo Gas Adjustment`，确认添加。

HACS负责下载集成文件；第5步负责在HA中启用传感器。这是一次性的确认，不需要输入账号、密码或电价。

默认会生成：

```text
sensor.tokyo_gas_fuel_adjustment
```

如果原来已经有同名实体，实际ID可能带后缀，以“开发者工具 → 状态”显示的为准。

## 从前一版YAML安装包升级

如果你此前已经安装过需要 `sensor: - platform: tokyo_gas_adjustment` 的1.x版：

1. 先从 `configuration.yaml` 或被包含的 `sensors.yaml` 中删除旧的 `platform: tokyo_gas_adjustment` 条目；其他传感器保留。
2. 禁用或删除旧的“每月10日抓取东京Gas单价”自动化。
3. 通过HACS安装新版文件并重启，然后按上面的第5步添加集成。

2.x版由集成内部定时，不再读取旧YAML平台配置。不会修改你的分时电量计量器或电费模板。

## 不经过HACS的本地安装

也可以把源码包中的 `custom_components/tokyo_gas_adjustment` 目录直接复制到HA配置目录的 `custom_components` 下，重启HA，再从“添加集成”界面添加。不要在 `configuration.yaml` 添加此集成。

## 查看结果和手动刷新

在“开发者工具 → 状态”中打开传感器。本包制作时官网验证得到：

```text
state: -5.32
unit_of_measurement: JPY/kWh
price_month: 2027-01
billing_start: 2026-12-10
billing_end: 2027-01-09
schedule_timezone: Asia/Tokyo
next_update: 2027-01-10T00:05:00+09:00
last_error: null
```

价格来自每次抓取结果，不是硬编码。`next_update` 为下一次计划更新，若发生持续错误，显示的可能是1小时后的重试时间。

手动刷新时，在“开发者工具 → 动作”执行：

```yaml
action: homeassistant.update_entity
target:
  entity_id: sensor.tokyo_gas_fuel_adjustment
```

## 接入电费模板

将调整单价来源改为此传感器，例如：

```jinja
{% set adjustment = states('sensor.tokyo_gas_fuel_adjustment') | float(0) %}
```

在电费传感器现有的可用性模板中，添加或替换对应检查项：

```jinja
is_number(states('sensor.tokyo_gas_fuel_adjustment'))
```

这只是 `{{ ... and ... }}` 中的一项，其他电量、基础费和单价的检查仍保留。

负数表示抵扣，公式中直接加上该单价即可。PDF列示的政府支援折扣已经计入A+B，不要重复扣除同一项折扣。

若你的月用电计量器按10日起算，应设置月周期、偏移9天，与价格账期一致。

## 更新失败

`last_error` 显示最近错误，系统日志也会记录原因。PDF变成扫描图片或布局明显变化时，解析可能失败；程序不会猜测价格或用0替代。

同一账期已有成功价格时，网络临时故障会保留该有效价格；超过其账期的缓存价格会显示不可用，等待成功更新。

## 开发和验证

```sh
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
python scripts/check_live.py
```

离线测试不保存PDF。在线检查直接从官网下载到内存，解析后只打印结果。

本包通过23项本地检查，覆盖动态文件名、东京时区、跨年账期、月度定时器触发、失败重试、恢复缓存、停止集成时取消定时器和请求、配置界面与重复添加保护。传感器生命周期测试使用HA接口替身，并非完整HA实例测试；仍需安装后验证一次传感器实际出现及 `next_update`。

## 官方数据与安装参考

- [东京Gas燃料调整说明](https://home.tokyo-gas.co.jp/gas_power/plan/power/adjustment.html)
- [东京Gas历史公告目录](https://home.tokyo-gas.co.jp/gas_power/plan/power/price.html)
- [HACS自定义仓库安装说明](https://www.hacs.dev/docs/faq/custom_repositories/)
- [HACS集成仓库结构](https://www.hacs.dev/docs/publish/integration/)

MIT License.
