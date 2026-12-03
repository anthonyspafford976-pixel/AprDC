<h1 align="center"><img src="assets/brand/aprdc-brand.png" width="56" alt="晶体猫"> AprDC</h1>

AprDC 用 Debye–Callaway 模型计算晶格热导率，也可以用自己的温度和热导率数据拟合散射参数。

**[直接下载 Windows 便携版](https://github.com/anthonyspafford976-pixel/AprDC/releases/latest)**

选文件名以 `win64-portable.zip` 结尾的压缩包。不用配 Python，解压整个文件夹，双击里面的 `AprDC.exe` 即可。

![AprDC 界面](docs/screenshot.png)

## 三步上手

1. **解压全包。** 在 ZIP 上右键选「全部解压」，把解压出来的 `AprDC` 文件夹放到顺手的位置。
2. **双击 `AprDC.exe`，试一次拟合。** 首次打开时点「载入通用合成示例」，保留默认温区，点「拟合并保存此步」。示例的 16 个数据点由 Γ = 0.04 生成。看一眼左侧「已保存」的点缺陷参数，就能核对这一步的结果。
3. **换成自己的数据。** 在「基体操作」里新建基体，填好参数后点「保存为我的基体」，下次打开会自动记住。再从「导入样品」粘贴 Excel 数据，或导入 CSV / XLSX 文件。要留存样品和拟合历史，退出前从右上角「导出」保存 Excel 工作簿。

## 常见问题

**把 `AprDC.exe` 单独拖到桌面，怎么打不开了？**

它启动时还要找同级的 `_internal` 文件夹。把 exe 放回原处，给桌面建个快捷方式就好。

**第一次打开，材料库怎么是空的？**

每个人从自己的基体库开始。想先熟悉按钮，可以载入合成示例。轮到自己的样品，再填实测声速和其他基体参数。给基体起个认得出的名字，两周后的自己会感谢你。

**Windows 弹出 SmartScreen 蓝框，怎么处理？**

先确认 ZIP 来自上面的项目发布页，再用 PowerShell 的 `Get-FileHash .\AprDC-v1.2.0-win64-portable.zip` 对照同页 `.sha256` 文件。校验值一致且你信任该来源时，可点「更多信息」→「仍要运行」。单位电脑若由管理员管控，按本机策略处理。

## 反馈与交流

使用中遇到 bug、数据格式不兼容，或者有想加的小功能，欢迎在 GitHub 提 Issue，也可以直接加 QQ 群交流反馈：1138662773（Apr答疑反馈）。

<details>
<summary>模型、数据列与单位</summary>

两列数据依次为温度 T（K）和晶格热导率 κL（W·m⁻¹·K⁻¹）。四列依次为 T、总热导率 κtot、塞贝克系数 S（μV/K）和电导率 σ。导入四列时按原始数据选择 S/m 或 S/cm，程序用 Kim–Snyder 关系估算洛伦兹数，再从 κtot 中扣除电子热导率。多个样品可横向并排，每个样品保留自己的温度列。「导入样品」菜单里可以另存标准模板。

模型使用完整 Callaway 积分。平均体积和平均质量都按**单个原子**填写，原胞原子数单列。参数页可点「核对 SI」检查换算值及截止温度。默认以声学截止温度 θa 积分，以 U + N 为本征基线。逐级拟合每步新增一种散射机制、放开一个参数，前序参数锁定。RMSE 与 κL 同单位，各步降幅取决于机制加入顺序。

频谱横轴按 10¹² rad/s 显示，工作簿使用 rad/s。主项频谱为 dκ₁/dω，温度曲线给出完整 κL。模型出处见 [Callaway（1959）](https://doi.org/10.1103/PhysRev.113.1046) 和 [Kim 等（2015）](https://doi.org/10.1063/1.4908244)。

</details>

<details>
<summary>从源码运行与打包（Windows x64）</summary>

在项目根目录用 64 位 CPython 3.13 创建环境并启动程序。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

用仓库自带的脚本构建便携版并运行离屏测试。

```powershell
.\build_windows.bat
```

脚本用 `AprDC.spec` 构建 onedir 目录版。打包分发时，将整个 `release\Qt6\AprDC\` 文件夹放入 ZIP。

</details>

<details>
<summary>许可证与第三方组件</summary>

AprDC 自有代码采用 [MIT 许可证](LICENSE)。随包组件的许可、源码获取方式和 Qt 动态库替换步骤见[第三方软件声明](THIRD_PARTY_NOTICE.md)。

</details>
