"""迷你公式计算器：在没有 Excel / WPS / LibreOffice 的电脑上，按 Excel 的规则算出单元格公式的值。

背景：
    Excel 奖池计算器里的公式，必须和 Python（src/incentive_math）算出的结果一致（误差 < 1e-9）。
    但 openpyxl 只会读写公式文本、不会计算；测试服务器上也没有装 Excel。
    所以这里写一个"只认识本项目用到的那几个函数"的小计算器，直接读 .xlsx 里的公式来算——
    测试比较的是【文件里真实存在的公式】，而不是"另外用 Python 重写一遍"。

支持的写法（够用就好，不追求完整）：
    数字、"文字"、TRUE/FALSE、单元格 A1 / $A$1、区域 A1:B5、跨表引用 '奖池计算器'!B5；
    运算符 + - * / ^ 和比较 = <> < > <= >=（优先级与 Excel 相同：负号比 ^ 先算）；
    函数 SUM SUMPRODUCT SUMIF IF AND ABS SQRT MAX MIN ROUND NORMSINV NORMSDIST CRITBINOM。
    遇到不认识的函数直接报错（NotImplementedError），绝不悄悄算成 0。
"""
import math
import re

from openpyxl.utils.cell import get_column_letter, range_boundaries
from scipy.stats import binom, norm

TOKEN_RE = re.compile(r"""
    (?P<ws>\s+)
  | (?P<string>"(?:[^"]|"")*")
  | (?P<func>[A-Za-z][A-Za-z0-9.]*(?=\())
  | (?P<ref>(?:'(?:[^']|'')+'!|[^\W\d][\w]*!)?\$?[A-Za-z]{1,3}\$?\d+(?::\$?[A-Za-z]{1,3}\$?\d+)?)
  | (?P<bool>TRUE|FALSE)
  | (?P<number>(?:\d+\.?\d*|\.\d+)(?:[Ee][+-]?\d+)?)
  | (?P<op><=|>=|<>|[-+*/^=<>(),])
""", re.VERBOSE)
COMPARE = {"=": lambda a, b: a == b, "<>": lambda a, b: a != b, "<": lambda a, b: a < b,
           ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b}


def tokenize(formula):
    """把公式文本切成一个个"词"：[(类型, 文本), ...]。"""
    tokens, pos = [], 0
    while pos < len(formula):
        m = TOKEN_RE.match(formula, pos)
        if not m:
            raise ValueError(f"看不懂的公式片段：{formula[pos:]!r}")
        if m.lastgroup != "ws":
            tokens.append((m.lastgroup, m.group()))
        pos = m.end()
    return tokens


class _Parser:
    """递归下降：每一层函数处理一种优先级，越往下优先级越高。结果是一棵嵌套的元组（语法树）。"""

    def __init__(self, tokens):
        self.tokens, self.i = tokens, 0

    def peek(self):
        return self.tokens[self.i] if self.i < len(self.tokens) else (None, None)

    def take(self, text=None):
        kind, value = self.peek()
        if text is not None and value != text:
            raise ValueError(f"这里应该是 {text!r}，实际是 {value!r}")
        self.i += 1
        return kind, value

    def parse(self):
        node = self.comparison()
        if self.i != len(self.tokens):
            raise ValueError(f"公式结尾有多余内容：{self.tokens[self.i:]}")
        return node

    def binary(self, next_level, ops):
        node = next_level()
        while self.peek()[1] in ops:
            op = self.take()[1]
            node = ("bin", op, node, next_level())
        return node

    def comparison(self):
        return self.binary(self.additive, COMPARE)

    def additive(self):
        return self.binary(self.term, ("+", "-"))

    def term(self):
        return self.binary(self.power, ("*", "/"))

    def power(self):
        return self.binary(self.unary, ("^",))

    def unary(self):
        if self.peek()[1] in ("-", "+"):
            sign = self.take()[1]
            return ("neg", self.unary()) if sign == "-" else self.unary()
        return self.primary()

    def primary(self):
        kind, value = self.take()
        if kind == "number":
            return ("num", float(value))
        if kind == "string":
            return ("str", value[1:-1].replace('""', '"'))
        if kind == "bool":
            return ("num", value == "TRUE")
        if kind == "ref":
            return ("ref", value)
        if kind == "func":
            self.take("(")
            args = []
            while self.peek()[1] != ")":
                args.append(self.comparison())
                if self.peek()[1] == ",":
                    self.take(",")
            self.take(")")
            return ("func", value.upper(), args)
        if value == "(":
            node = self.comparison()
            self.take(")")
            return node
        raise ValueError(f"不认识的公式元素：{value!r}")


def _num(x):
    """算术里的取值规则：空格子 = 0，TRUE = 1。"""
    return 0.0 if x is None else float(x)


def _flatten(args):
    """把参数里的区域（二维列表）摊平成一维列表。"""
    out = []
    for a in args:
        out.extend(v for row in a for v in row) if isinstance(a, list) else out.append(a)
    return out


def _numbers(args):
    """SUM / MAX / MIN 只看数字：文字、空格子被忽略（与 Excel 相同）。"""
    return [float(v) for v in _flatten(args) if isinstance(v, (int, float)) and not isinstance(v, bool)]


def _excel_round(x, digits):
    """Excel 的 ROUND 是"四舍五入、远离 0"：ROUND(2.5,0) = 3；Python 的 round(2.5) = 2（银行家舍入）。"""
    factor = 10 ** int(digits)
    return math.copysign(math.floor(abs(x) * factor + 0.5) / factor, x)


def _criteria(crit):
    """SUMIF 的条件：">0" 这样的文字，或者一个数字（= 等于它）。"""
    if isinstance(crit, str):
        m = re.fullmatch(r"(<=|>=|<>|<|>|=)?(.*)", crit.strip())
        op, target = m.group(1) or "=", float(m.group(2))
    else:
        op, target = "=", float(crit)
    return lambda v: isinstance(v, (int, float)) and COMPARE[op](float(v), target)


def _sumproduct(*ranges):
    columns = [_flatten([r]) for r in ranges]
    return sum(math.prod(_num(v) if isinstance(v, (int, float)) else 0.0 for v in vals) for vals in zip(*columns))


FUNCTIONS = {
    "SUM": lambda *a: sum(_numbers(a)),
    "MAX": lambda *a: max(_numbers(a)),
    "MIN": lambda *a: min(_numbers(a)),
    "ABS": lambda x: abs(_num(x)),
    "SQRT": lambda x: math.sqrt(_num(x)),
    "ROUND": lambda x, d: _excel_round(_num(x), _num(d)),
    "AND": lambda *a: all(bool(v) for v in _flatten(a)),
    "SUMPRODUCT": _sumproduct,
    "SUMIF": lambda rng, crit, sum_rng: sum(_num(s) for v, s in zip(_flatten([rng]), _flatten([sum_rng]))
                                            if _criteria(crit)(v)),
    "NORMSINV": lambda p: float(norm.ppf(_num(p))),         # 标准正态分布的分位数（z 值）
    "NORMSDIST": lambda z: float(norm.cdf(_num(z))),        # 标准正态分布的累计概率
    "CRITBINOM": lambda n, p, a: float(binom.ppf(_num(a), int(_num(n)), _num(p))),  # 二项分布的分位数
}


class WorkbookEvaluator:
    """读取一个 openpyxl 工作簿（load_workbook 时不要加 data_only），按需计算任意单元格。

    算过的格子会记下来（缓存），同一个格子只算一次。
    """

    def __init__(self, workbook):
        self.wb = workbook
        self.cache = {}

    def value(self, sheet, coord):
        """工作表 sheet 里格子 coord（如 "B5"）的值：常量原样返回，公式先算出来。"""
        key = (sheet, coord.replace("$", "").upper())
        if key not in self.cache:
            raw = self.wb[sheet][key[1]].value
            self.cache[key] = self.formula(raw[1:], sheet) if isinstance(raw, str) and raw.startswith("=") else raw
        return self.cache[key]

    def formula(self, text, sheet):
        """计算一段公式文本（不含开头的 "="），sheet 是公式所在的工作表（不写表名的引用都指它）。"""
        return self._eval(_Parser(tokenize(text)).parse(), sheet)

    def _ref(self, ref, sheet):
        if "!" in ref:
            sheet, ref = ref.rsplit("!", 1)
            sheet = sheet[1:-1].replace("''", "'") if sheet.startswith("'") else sheet
        ref = ref.replace("$", "").upper()
        if ":" not in ref:
            return self.value(sheet, ref)
        min_col, min_row, max_col, max_row = range_boundaries(ref)
        # 按"从上到下、从左到右"的顺序算：保底递推表这种长链，每一行都只依赖已经算好的上一行，不会递归太深
        return [[self.value(sheet, f"{get_column_letter(c)}{r}") for c in range(min_col, max_col + 1)]
                for r in range(min_row, max_row + 1)]

    def _eval(self, node, sheet):
        kind = node[0]
        if kind in ("num", "str"):
            return node[1]
        if kind == "ref":
            return self._ref(node[1], sheet)
        if kind == "neg":
            return -_num(self._eval(node[1], sheet))
        if kind == "bin":
            _, op, left, right = node
            a, b = self._eval(left, sheet), self._eval(right, sheet)
            if op in COMPARE:
                if isinstance(a, str) or isinstance(b, str):
                    return COMPARE[op](str(a or ""), str(b or ""))
                return COMPARE[op](_num(a), _num(b))
            a, b = _num(a), _num(b)
            if op == "+":
                return a + b
            if op == "-":
                return a - b
            if op == "*":
                return a * b
            return a / b if op == "/" else a**b
        _, name, args = node                                # 函数
        if name == "IF":                                    # IF 只算被选中的那一支（1/0 不会出错）
            chosen = args[1] if self._eval(args[0], sheet) else (args[2] if len(args) > 2 else ("num", False))
            return self._eval(chosen, sheet)
        if name not in FUNCTIONS:
            raise NotImplementedError(f"迷你计算器不支持函数 {name}：请在 FUNCTIONS 里实现它，或者换一种写法")
        return FUNCTIONS[name](*[self._eval(a, sheet) for a in args])
