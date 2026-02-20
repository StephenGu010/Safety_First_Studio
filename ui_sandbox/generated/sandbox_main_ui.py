# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'sandbox_main.ui'
##
## Created by: Qt User Interface Compiler version 6.10.2
##
## WARNING! All changes made in this file will be lost when recompiling UI file!
################################################################################

from PySide6.QtCore import (QCoreApplication, QDate, QDateTime, QLocale,
    QMetaObject, QObject, QPoint, QRect,
    QSize, QTime, QUrl, Qt)
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QCursor,
    QFont, QFontDatabase, QGradient, QIcon,
    QImage, QKeySequence, QLinearGradient, QPainter,
    QPalette, QPixmap, QRadialGradient, QTransform)
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QGridLayout,
    QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QSizePolicy, QVBoxLayout, QWidget)

class Ui_SandboxMain(object):
    def setupUi(self, SandboxMain):
        if not SandboxMain.objectName():
            SandboxMain.setObjectName(u"SandboxMain")
        SandboxMain.resize(980, 640)
        self.verticalLayout = QVBoxLayout(SandboxMain)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.titleLabel = QLabel(SandboxMain)
        self.titleLabel.setObjectName(u"titleLabel")

        self.verticalLayout.addWidget(self.titleLabel)

        self.frame = QFrame(SandboxMain)
        self.frame.setObjectName(u"frame")
        self.frame.setFrameShape(QFrame.StyledPanel)
        self.gridLayout = QGridLayout(self.frame)
        self.gridLayout.setObjectName(u"gridLayout")
        self.label1 = QLabel(self.frame)
        self.label1.setObjectName(u"label1")

        self.gridLayout.addWidget(self.label1, 0, 0, 1, 1)

        self.lineEditA = QLineEdit(self.frame)
        self.lineEditA.setObjectName(u"lineEditA")

        self.gridLayout.addWidget(self.lineEditA, 0, 1, 1, 1)

        self.label2 = QLabel(self.frame)
        self.label2.setObjectName(u"label2")

        self.gridLayout.addWidget(self.label2, 1, 0, 1, 1)

        self.comboBoxB = QComboBox(self.frame)
        self.comboBoxB.addItem("")
        self.comboBoxB.addItem("")
        self.comboBoxB.setObjectName(u"comboBoxB")

        self.gridLayout.addWidget(self.comboBoxB, 1, 1, 1, 1)

        self.plainTextEdit = QPlainTextEdit(self.frame)
        self.plainTextEdit.setObjectName(u"plainTextEdit")

        self.gridLayout.addWidget(self.plainTextEdit, 2, 0, 1, 2)

        self.pushButton = QPushButton(self.frame)
        self.pushButton.setObjectName(u"pushButton")

        self.gridLayout.addWidget(self.pushButton, 3, 1, 1, 1)


        self.verticalLayout.addWidget(self.frame)


        self.retranslateUi(SandboxMain)

        QMetaObject.connectSlotsByName(SandboxMain)
    # setupUi

    def retranslateUi(self, SandboxMain):
        SandboxMain.setWindowTitle(QCoreApplication.translate("SandboxMain", u"Safety First UI Sandbox", None))
        self.titleLabel.setText(QCoreApplication.translate("SandboxMain", u"UI Sandbox Prototype", None))
        self.label1.setText(QCoreApplication.translate("SandboxMain", u"Input A", None))
        self.label2.setText(QCoreApplication.translate("SandboxMain", u"Input B", None))
        self.comboBoxB.setItemText(0, QCoreApplication.translate("SandboxMain", u"Option 1", None))
        self.comboBoxB.setItemText(1, QCoreApplication.translate("SandboxMain", u"Option 2", None))

        self.pushButton.setText(QCoreApplication.translate("SandboxMain", u"Apply", None))
    # retranslateUi

