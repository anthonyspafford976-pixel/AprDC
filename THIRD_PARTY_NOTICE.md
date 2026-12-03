# AprDC 第三方软件声明

AprDC 自有代码采用 MIT 许可，全文见 `LICENSE`。Windows 目录版随附的组件保留各自的版权与许可证。发行目录中的 `_internal/licenses/` 包含许可证文本和构建环境中各运行时包提供的声明。

| 组件 | 本项目使用的许可及说明 |
| --- | --- |
| PySide6、Shiboken6、Qt 6 | 本项目使用 Qt for Python 6.11.2 的开源绑定和支持 LGPL 的 Qt 模块，按 GNU LGPL v3 动态链接。Qt 各模块和其中的第三方代码按各自条款分发。 |
| CPython | Python Software Foundation License 及解释器附带的历史和第三方声明 |
| NumPy、SciPy | 主项目均为 BSD 3-Clause。Windows wheel 中的线性代数库、编译器运行时和其他第三方代码另有条款，包括相关 GCC Runtime Library Exception。 |
| Matplotlib | Matplotlib License（基于 PSF 许可）。其字库和所含第三方代码另附声明。 |
| openpyxl、et_xmlfile | MIT。et_xmlfile 还附有来自 Python 标准库的代码许可。 |
| contourpy、cycler、kiwisolver | 分别为 BSD 3-Clause、BSD 3-Clause、Modified BSD。 |
| fontTools、pyparsing | MIT，fontTools 附有外部代码声明。 |
| Pillow | MIT-CMU（HPND）及所含图像库的许可证。 |
| packaging、python-dateutil | packaging 可选 Apache 2.0 或 BSD 2-Clause。python-dateutil 4.0.0 随包声明允许对全部代码使用 BSD 3-Clause，部分代码另可选 Apache 2.0。 |
| tzdata | Python 软件包采用 Apache 2.0，历史时区数据另见随包说明。 |
| PyInstaller 引导程序 | GPL v2 或更高版本，附允许分发冻结程序的引导程序例外。 |

运行时依赖版本见 `requirements.txt`。数值库 wheel 的附带组件与许可证以随包文本为准。[NumPy](https://numpy.org/doc/stable/license.html) · [SciPy](https://github.com/scipy/scipy/blob/main/LICENSE.txt) · [Matplotlib](https://matplotlib.org/stable/project/license.html) · [openpyxl](https://openpyxl.readthedocs.io/en/stable/licence.html) · [PyInstaller](https://pyinstaller.org/en/stable/license.html)

## 替换 Qt 动态库

1. 关闭 AprDC，备份整个发行目录。在 `AprDC.exe` 同级的 `_internal/PySide6/` 中定位 `Qt6Core.dll`、`Qt6Gui.dll`、`Qt6Widgets.dll` 等动态库及其插件目录。Shiboken 运行时位于 `_internal/shiboken6/`。
2. 使用为相同 Windows 架构、兼容编译器和 ABI 构建的 Qt 库替换对应 DLL。保留原文件名和相对路径，同时替换需要与该构建匹配的插件。替换 Python 绑定时也需匹配冻结程序内的 CPython ABI。
3. 从完整目录运行 `AprDC.exe`。用户可以运行、修改和替换所用 LGPL 库，并为调试这些修改进行逆向工程。LGPL v3 及其引用的 GPL v3 全文分别随附于 `licenses/LGPL-3.0.txt`、`licenses/GPL-3.0.txt`。[Qt for Python 许可](https://doc.qt.io/qtforpython-6/licenses.html) · [Qt 的 LGPL 说明](https://www.qt.io/development/open-source-lgpl-obligations)

使用的 Qt 与绑定来自官方 wheel。对应上游源码可按版本取得。分发二进制的发布者应按所选分发方式同时提供这些库的完整对应源码、构建修改（如有）或符合许可证要求的源码获取安排，并保留所用模块的第三方声明。[Qt 6.11.2 源码归档](https://download.qt.io/archive/qt/6.11/6.11.2/single/) · [PySide6 与 Shiboken6 源码](https://code.qt.io/cgit/pyside/pyside-setup.git/tree/?h=v6.11.2) · [Qt 第三方组件](https://doc.qt.io/qt-6/licenses-used-in-qt.html)
