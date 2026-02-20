# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'rviz_widget.ui'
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
from PySide6.QtWidgets import (QApplication, QComboBox, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QSizePolicy, QSpacerItem, QVBoxLayout,
    QWidget)

class Ui_RvizWidget(object):
    def setupUi(self, rvizWidget):
        if not rvizWidget.objectName():
            rvizWidget.setObjectName(u"rvizWidget")
        rvizWidget.resize(1213, 971)
        self.rootLayout = QVBoxLayout(rvizWidget)
        self.rootLayout.setSpacing(10)
        self.rootLayout.setObjectName(u"rootLayout")
        self.cfg_box = QGroupBox(rvizWidget)
        self.cfg_box.setObjectName(u"cfg_box")
        sizePolicy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        sizePolicy.setHorizontalStretch(0)
        sizePolicy.setVerticalStretch(0)
        sizePolicy.setHeightForWidth(self.cfg_box.sizePolicy().hasHeightForWidth())
        self.cfg_box.setSizePolicy(sizePolicy)
        self.cfg_grid = QGridLayout(self.cfg_box)
        self.cfg_grid.setSpacing(8)
        self.cfg_grid.setObjectName(u"cfg_grid")
        self.lbl_urdf_title = QLabel(self.cfg_box)
        self.lbl_urdf_title.setObjectName(u"lbl_urdf_title")
        sizePolicy1 = QSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        sizePolicy1.setHorizontalStretch(0)
        sizePolicy1.setVerticalStretch(0)
        sizePolicy1.setHeightForWidth(self.lbl_urdf_title.sizePolicy().hasHeightForWidth())
        self.lbl_urdf_title.setSizePolicy(sizePolicy1)

        self.cfg_grid.addWidget(self.lbl_urdf_title, 3, 0, 1, 1)

        self.lbl_rsp_cmd = QLabel(self.cfg_box)
        self.lbl_rsp_cmd.setObjectName(u"lbl_rsp_cmd")
        sizePolicy1.setHeightForWidth(self.lbl_rsp_cmd.sizePolicy().hasHeightForWidth())
        self.lbl_rsp_cmd.setSizePolicy(sizePolicy1)

        self.cfg_grid.addWidget(self.lbl_rsp_cmd, 5, 0, 1, 1)

        self.lbl_rviz_cmd = QLabel(self.cfg_box)
        self.lbl_rviz_cmd.setObjectName(u"lbl_rviz_cmd")
        sizePolicy1.setHeightForWidth(self.lbl_rviz_cmd.sizePolicy().hasHeightForWidth())
        self.lbl_rviz_cmd.setSizePolicy(sizePolicy1)

        self.cfg_grid.addWidget(self.lbl_rviz_cmd, 6, 0, 1, 1)

        self.lbl_joint_names = QLabel(self.cfg_box)
        self.lbl_joint_names.setObjectName(u"lbl_joint_names")
        sizePolicy1.setHeightForWidth(self.lbl_joint_names.sizePolicy().hasHeightForWidth())
        self.lbl_joint_names.setSizePolicy(sizePolicy1)

        self.cfg_grid.addWidget(self.lbl_joint_names, 4, 0, 1, 1)

        self.lbl_ros_setup = QLabel(self.cfg_box)
        self.lbl_ros_setup.setObjectName(u"lbl_ros_setup")
        sizePolicy1.setHeightForWidth(self.lbl_ros_setup.sizePolicy().hasHeightForWidth())
        self.lbl_ros_setup.setSizePolicy(sizePolicy1)

        self.cfg_grid.addWidget(self.lbl_ros_setup, 0, 0, 1, 1)

        self.edt_ros_setup = QLineEdit(self.cfg_box)
        self.edt_ros_setup.setObjectName(u"edt_ros_setup")

        self.cfg_grid.addWidget(self.edt_ros_setup, 0, 1, 1, 4)

        self.edt_rviz_cmd = QLineEdit(self.cfg_box)
        self.edt_rviz_cmd.setObjectName(u"edt_rviz_cmd")

        self.cfg_grid.addWidget(self.edt_rviz_cmd, 6, 1, 1, 4)

        self.edt_ws_setup = QLineEdit(self.cfg_box)
        self.edt_ws_setup.setObjectName(u"edt_ws_setup")

        self.cfg_grid.addWidget(self.edt_ws_setup, 1, 1, 1, 4)

        self.lbl_ws_setup = QLabel(self.cfg_box)
        self.lbl_ws_setup.setObjectName(u"lbl_ws_setup")
        sizePolicy1.setHeightForWidth(self.lbl_ws_setup.sizePolicy().hasHeightForWidth())
        self.lbl_ws_setup.setSizePolicy(sizePolicy1)

        self.cfg_grid.addWidget(self.lbl_ws_setup, 1, 0, 1, 1)

        self.lbl_rviz_cfg = QLabel(self.cfg_box)
        self.lbl_rviz_cfg.setObjectName(u"lbl_rviz_cfg")
        sizePolicy1.setHeightForWidth(self.lbl_rviz_cfg.sizePolicy().hasHeightForWidth())
        self.lbl_rviz_cfg.setSizePolicy(sizePolicy1)

        self.cfg_grid.addWidget(self.lbl_rviz_cfg, 2, 0, 1, 1)

        self.edt_joint_names = QLineEdit(self.cfg_box)
        self.edt_joint_names.setObjectName(u"edt_joint_names")

        self.cfg_grid.addWidget(self.edt_joint_names, 4, 1, 1, 4)

        self.lbl_urdf = QLabel(self.cfg_box)
        self.lbl_urdf.setObjectName(u"lbl_urdf")
        self.lbl_urdf.setWordWrap(True)

        self.cfg_grid.addWidget(self.lbl_urdf, 3, 1, 1, 4)

        self.edt_rviz_cfg = QLineEdit(self.cfg_box)
        self.edt_rviz_cfg.setObjectName(u"edt_rviz_cfg")

        self.cfg_grid.addWidget(self.edt_rviz_cfg, 2, 1, 1, 3)

        self.btn_pick_rviz_cfg = QPushButton(self.cfg_box)
        self.btn_pick_rviz_cfg.setObjectName(u"btn_pick_rviz_cfg")

        self.cfg_grid.addWidget(self.btn_pick_rviz_cfg, 2, 4, 1, 1)

        self.edt_rsp_cmd = QLineEdit(self.cfg_box)
        self.edt_rsp_cmd.setObjectName(u"edt_rsp_cmd")

        self.cfg_grid.addWidget(self.edt_rsp_cmd, 5, 1, 1, 4)


        self.rootLayout.addWidget(self.cfg_box)

        self.ctl_box = QGroupBox(rvizWidget)
        self.ctl_box.setObjectName(u"ctl_box")
        self.ctl_root = QVBoxLayout(self.ctl_box)
        self.ctl_root.setSpacing(8)
        self.ctl_root.setObjectName(u"ctl_root")
        self.row_top = QHBoxLayout()
        self.row_top.setObjectName(u"row_top")
        self.lbl_stack_mode = QLabel(self.ctl_box)
        self.lbl_stack_mode.setObjectName(u"lbl_stack_mode")

        self.row_top.addWidget(self.lbl_stack_mode)

        self.cmb_stack_mode = QComboBox(self.ctl_box)
        self.cmb_stack_mode.addItem("")
        self.cmb_stack_mode.addItem("")
        self.cmb_stack_mode.addItem("")
        self.cmb_stack_mode.setObjectName(u"cmb_stack_mode")

        self.row_top.addWidget(self.cmb_stack_mode)

        self.btn_diag_env = QPushButton(self.ctl_box)
        self.btn_diag_env.setObjectName(u"btn_diag_env")

        self.row_top.addWidget(self.btn_diag_env)

        self.btn_auto_cfg = QPushButton(self.ctl_box)
        self.btn_auto_cfg.setObjectName(u"btn_auto_cfg")

        self.row_top.addWidget(self.btn_auto_cfg)

        self.btn_calibrate_offsets = QPushButton(self.ctl_box)
        self.btn_calibrate_offsets.setObjectName(u"btn_calibrate_offsets")

        self.row_top.addWidget(self.btn_calibrate_offsets)

        self.btn_apply_suggestions = QPushButton(self.ctl_box)
        self.btn_apply_suggestions.setObjectName(u"btn_apply_suggestions")

        self.row_top.addWidget(self.btn_apply_suggestions)

        self.btn_preflight = QPushButton(self.ctl_box)
        self.btn_preflight.setObjectName(u"btn_preflight")

        self.row_top.addWidget(self.btn_preflight)

        self.spacer_row_top = QSpacerItem(20, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.row_top.addItem(self.spacer_row_top)


        self.ctl_root.addLayout(self.row_top)

        self.row_bottom = QHBoxLayout()
        self.row_bottom.setObjectName(u"row_bottom")
        self.btn_start = QPushButton(self.ctl_box)
        self.btn_start.setObjectName(u"btn_start")

        self.row_bottom.addWidget(self.btn_start)

        self.btn_stop = QPushButton(self.ctl_box)
        self.btn_stop.setObjectName(u"btn_stop")

        self.row_bottom.addWidget(self.btn_stop)

        self.btn_save_cfg = QPushButton(self.ctl_box)
        self.btn_save_cfg.setObjectName(u"btn_save_cfg")

        self.row_bottom.addWidget(self.btn_save_cfg)

        self.btn_save_profile = QPushButton(self.ctl_box)
        self.btn_save_profile.setObjectName(u"btn_save_profile")

        self.row_bottom.addWidget(self.btn_save_profile)

        self.btn_load_profile = QPushButton(self.ctl_box)
        self.btn_load_profile.setObjectName(u"btn_load_profile")

        self.row_bottom.addWidget(self.btn_load_profile)

        self.spacer_row_bottom = QSpacerItem(20, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.row_bottom.addItem(self.spacer_row_bottom)


        self.ctl_root.addLayout(self.row_bottom)

        self.row_status = QHBoxLayout()
        self.row_status.setObjectName(u"row_status")
        self.lbl_mode = QLabel(self.ctl_box)
        self.lbl_mode.setObjectName(u"lbl_mode")

        self.row_status.addWidget(self.lbl_mode)

        self.lbl_env_mode = QLabel(self.ctl_box)
        self.lbl_env_mode.setObjectName(u"lbl_env_mode")

        self.row_status.addWidget(self.lbl_env_mode)

        self.lbl_distro = QLabel(self.ctl_box)
        self.lbl_distro.setObjectName(u"lbl_distro")

        self.row_status.addWidget(self.lbl_distro)

        self.lbl_bridge_py = QLabel(self.ctl_box)
        self.lbl_bridge_py.setObjectName(u"lbl_bridge_py")

        self.row_status.addWidget(self.lbl_bridge_py)

        self.lbl_bridge = QLabel(self.ctl_box)
        self.lbl_bridge.setObjectName(u"lbl_bridge")

        self.row_status.addWidget(self.lbl_bridge)

        self.lbl_rsp = QLabel(self.ctl_box)
        self.lbl_rsp.setObjectName(u"lbl_rsp")

        self.row_status.addWidget(self.lbl_rsp)

        self.lbl_rviz = QLabel(self.ctl_box)
        self.lbl_rviz.setObjectName(u"lbl_rviz")

        self.row_status.addWidget(self.lbl_rviz)

        self.spacer_row_status = QSpacerItem(20, 20, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self.row_status.addItem(self.spacer_row_status)


        self.ctl_root.addLayout(self.row_status)


        self.rootLayout.addWidget(self.ctl_box)

        self.summary_box = QGroupBox(rvizWidget)
        self.summary_box.setObjectName(u"summary_box")
        self.summary_layout = QVBoxLayout(self.summary_box)
        self.summary_layout.setObjectName(u"summary_layout")
        self.err_view = QPlainTextEdit(self.summary_box)
        self.err_view.setObjectName(u"err_view")
        self.err_view.setMinimumSize(QSize(0, 110))
        self.err_view.setReadOnly(True)
        self.err_view.setMaximumBlockCount(300)

        self.summary_layout.addWidget(self.err_view)


        self.rootLayout.addWidget(self.summary_box)

        self.log_box = QGroupBox(rvizWidget)
        self.log_box.setObjectName(u"log_box")
        self.log_layout = QVBoxLayout(self.log_box)
        self.log_layout.setObjectName(u"log_layout")
        self.log_view = QPlainTextEdit(self.log_box)
        self.log_view.setObjectName(u"log_view")
        self.log_view.setMinimumSize(QSize(0, 280))
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(25000)

        self.log_layout.addWidget(self.log_view)


        self.rootLayout.addWidget(self.log_box)


        self.retranslateUi(rvizWidget)

        QMetaObject.connectSlotsByName(rvizWidget)
    # setupUi

    def retranslateUi(self, rvizWidget):
        self.cfg_box.setTitle(QCoreApplication.translate("RvizWidget", u"RViz Runtime Config", None))
        self.lbl_urdf_title.setText(QCoreApplication.translate("RvizWidget", u"URDF", None))
        self.lbl_rsp_cmd.setText(QCoreApplication.translate("RvizWidget", u"RSP command", None))
        self.lbl_rviz_cmd.setText(QCoreApplication.translate("RvizWidget", u"RViz/MoveIt command", None))
        self.lbl_joint_names.setText(QCoreApplication.translate("RvizWidget", u"Joint names", None))
        self.lbl_ros_setup.setText(QCoreApplication.translate("RvizWidget", u"ROS setup", None))
        self.edt_rviz_cmd.setPlaceholderText(QCoreApplication.translate("RvizWidget", u"rviz2 -d '{rviz_config_path}'  \u6216  ros2 launch <pkg> demo.launch.py", None))
        self.lbl_ws_setup.setText(QCoreApplication.translate("RvizWidget", u"Workspace setup", None))
        self.lbl_rviz_cfg.setText(QCoreApplication.translate("RvizWidget", u"RViz config path", None))
        self.edt_joint_names.setPlaceholderText(QCoreApplication.translate("RvizWidget", u"joint1,joint2,joint3,joint4,joint5,joint6", None))
        self.lbl_urdf.setText(QCoreApplication.translate("RvizWidget", u"-", None))
        self.btn_pick_rviz_cfg.setText(QCoreApplication.translate("RvizWidget", u"Browse RViz Config", None))
        self.edt_rsp_cmd.setPlaceholderText(QCoreApplication.translate("RvizWidget", u"ros2 run robot_state_publisher robot_state_publisher --ros-args --params-file ...", None))
        self.ctl_box.setTitle(QCoreApplication.translate("RvizWidget", u"RViz Controls", None))
        self.lbl_stack_mode.setText(QCoreApplication.translate("RvizWidget", u"Stack Mode", None))
        self.cmb_stack_mode.setItemText(0, QCoreApplication.translate("RvizWidget", u"Auto", None))
        self.cmb_stack_mode.setItemText(1, QCoreApplication.translate("RvizWidget", u"RViz", None))
        self.cmb_stack_mode.setItemText(2, QCoreApplication.translate("RvizWidget", u"MoveIt", None))

        self.btn_diag_env.setText(QCoreApplication.translate("RvizWidget", u"Diagnose ROS Env", None))
        self.btn_auto_cfg.setText(QCoreApplication.translate("RvizWidget", u"Auto Configure from URDF", None))
        self.btn_calibrate_offsets.setText(QCoreApplication.translate("RvizWidget", u"Calibrate 6-DOF Offsets", None))
        self.btn_apply_suggestions.setText(QCoreApplication.translate("RvizWidget", u"Apply Suggestions (Session)", None))
        self.btn_preflight.setText(QCoreApplication.translate("RvizWidget", u"Preflight Check", None))
        self.btn_start.setText(QCoreApplication.translate("RvizWidget", u"Start RViz Stack", None))
        self.btn_stop.setText(QCoreApplication.translate("RvizWidget", u"Stop RViz Stack", None))
        self.btn_save_cfg.setText(QCoreApplication.translate("RvizWidget", u"Save Config", None))
        self.btn_save_profile.setText(QCoreApplication.translate("RvizWidget", u"Save Profile As...", None))
        self.btn_load_profile.setText(QCoreApplication.translate("RvizWidget", u"Load Profile...", None))
        self.lbl_mode.setText(QCoreApplication.translate("RvizWidget", u"Config Mode: CUSTOM", None))
        self.lbl_env_mode.setText(QCoreApplication.translate("RvizWidget", u"Env Mode: -", None))
        self.lbl_distro.setText(QCoreApplication.translate("RvizWidget", u"Detected Distro: -", None))
        self.lbl_bridge_py.setText(QCoreApplication.translate("RvizWidget", u"Bridge Python: -", None))
        self.lbl_bridge.setText(QCoreApplication.translate("RvizWidget", u"Bridge: OFF", None))
        self.lbl_rsp.setText(QCoreApplication.translate("RvizWidget", u"RSP: OFF", None))
        self.lbl_rviz.setText(QCoreApplication.translate("RvizWidget", u"RViz: OFF", None))
        self.summary_box.setTitle(QCoreApplication.translate("RvizWidget", u"Blocking / Warning Summary", None))
        self.err_view.setPlaceholderText(QCoreApplication.translate("RvizWidget", u"Latest preflight/runtime errors and suggested actions...", None))
        self.log_box.setTitle(QCoreApplication.translate("RvizWidget", u"RViz Log", None))
        self.log_view.setPlaceholderText(QCoreApplication.translate("RvizWidget", u"Runtime logs from bridge / robot_state_publisher / rviz...", None))
        pass
    # retranslateUi

